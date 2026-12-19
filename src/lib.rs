use std::sync::Arc;
use pyo3::prelude::*;
use pyo3_async_runtimes::tokio::future_into_py;
use reqwest::{Client as HttpClient, Url};
use serde_json::Value;
use tokio::sync::Semaphore;

struct Inner {
    http: HttpClient,
    base_url: Url,
    token: String,
    permits: Arc<Semaphore>,
}

#[pyclass]
struct Client {
    inner: Arc<Inner>,
}

#[pymethods]
impl Client {
    #[new]
    #[pyo3(signature = (token, base_url="https://botapi.rubika.ir/v3/".to_string(), timeout_secs=20, max_concurrency=64))]
    fn new(
        token: String,
        base_url: String,
        timeout_secs: u64,
        max_concurrency: usize,
    ) -> PyResult<Self> {
        if token.trim().is_empty() {
            return Err(pyo3::exceptions::PyValueError::new_err("token must not be empty"));
        }
        if max_concurrency == 0 {
            return Err(pyo3::exceptions::PyValueError::new_err("max_concurrency must be greater than zero"));
        }

        let base_url = Url::parse(&base_url)
            .map_err(|e| pyo3::exceptions::PyValueError::new_err(format!("invalid base_url: {e}")))?;
        if base_url.scheme() != "https" && !base_url.host_str().unwrap_or("").eq("localhost") {
            return Err(pyo3::exceptions::PyValueError::new_err("base_url must use HTTPS (HTTP is allowed only for localhost)"));
        }

        let http = HttpClient::builder()
            .timeout(std::time::Duration::from_secs(timeout_secs.max(1)))
            .pool_max_idle_per_host(max_concurrency.min(32))
            .tcp_nodelay(true)
            .http2_adaptive_window(true)
            .build()
            .map_err(|e| pyo3::exceptions::PyRuntimeError::new_err(format!("HTTP client initialization failed: {e}")))?;

        Ok(Self {
            inner: Arc::new(Inner {
                http,
                base_url,
                token,
                permits: Arc::new(Semaphore::new(max_concurrency)),
            }),
        })
    }

    fn call_json<'py>(
        &self,
        py: Python<'py>,
        method: String,
        payload_json: Option<String>,
    ) -> PyResult<Bound<'py, PyAny>> {
        if method.is_empty() || !method.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
            return Err(pyo3::exceptions::PyValueError::new_err("method must contain only ASCII letters, digits, and underscores"));
        }

        let inner = Arc::clone(&self.inner);
        let payload: Value = match payload_json {
            Some(raw) => serde_json::from_str(&raw)
                .map_err(|e| pyo3::exceptions::PyValueError::new_err(format!("payload must be valid JSON: {e}")))?,
            None => serde_json::json!({}),
        };

        future_into_py(py, async move {
            let _permit = inner.permits.clone().acquire_owned().await
                .map_err(|_| pyo3::exceptions::PyRuntimeError::new_err("request scheduler is closed"))?;

            let mut endpoint = inner.base_url.clone();
            {
                let mut segments = endpoint.path_segments_mut()
                    .map_err(|_| pyo3::exceptions::PyRuntimeError::new_err("base_url cannot be used as an API base"))?;
                segments.pop_if_empty();
                segments.push(&inner.token);
                segments.push(&method);
            }

            let response = inner.http
                .post(endpoint)
                .json(&payload)
                .send()
                .await
                .map_err(|e| pyo3::exceptions::PyConnectionError::new_err(format!("request failed: {e}")))?
                .error_for_status()
                .map_err(|e| pyo3::exceptions::PyRuntimeError::new_err(format!("API returned an HTTP error: {e}")))?;

            response.text().await
                .map_err(|e| pyo3::exceptions::PyRuntimeError::new_err(format!("could not read API response: {e}")))
        })
    }

    fn available_request_slots(&self) -> usize {
        self.inner.permits.available_permits()
    }

    fn __repr__(&self) -> String {
        "WebukaNativeClient(<token hidden>)".to_string()
    }
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<Client>()?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    #[test]
    fn method_names_are_expected_to_be_path_safe() {
        let valid = "get_updates";
        assert!(valid.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_'));
        let invalid = "../get_updates";
        assert!(!invalid.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_'));
    }
}
