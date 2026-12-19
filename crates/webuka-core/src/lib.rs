use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use reqwest::{Client, Url};
use serde_json::Value;
use std::sync::Arc;
use std::time::Duration;
use tokio::sync::Semaphore;

#[pyclass]
struct NativeClient {
    base_url: Url,
    token: String,
    client: Client,
    request_slots: Arc<Semaphore>,
}

#[pymethods]
impl NativeClient {
    #[new]
    #[pyo3(signature = (token, base_url = "https://botapi.rubika.ir/v3", timeout_seconds = 30, max_concurrent_requests = 16))]
    fn new(
        token: String,
        base_url: &str,
        timeout_seconds: u64,
        max_concurrent_requests: usize,
    ) -> PyResult<Self> {
        if token.trim().is_empty() {
            return Err(PyValueError::new_err("token must not be empty"));
        }
        if token.contains('/') || token.contains('?') || token.contains('#') {
            return Err(PyValueError::new_err(
                "token contains invalid URL characters",
            ));
        }
        if timeout_seconds == 0 {
            return Err(PyValueError::new_err(
                "timeout_seconds must be greater than zero",
            ));
        }
        if max_concurrent_requests == 0 {
            return Err(PyValueError::new_err(
                "max_concurrent_requests must be greater than zero",
            ));
        }

        let mut base = Url::parse(base_url)
            .map_err(|_| PyValueError::new_err("base_url must be a valid absolute URL"))?;
        let local_http = base
            .host_str()
            .is_some_and(|host| host == "localhost" || host == "127.0.0.1");
        if base.scheme() != "https" && !(base.scheme() == "http" && local_http) {
            return Err(PyValueError::new_err(
                "base_url must use HTTPS (HTTP is allowed only for localhost tests)",
            ));
        }
        if base.query().is_some() || base.fragment().is_some() {
            return Err(PyValueError::new_err(
                "base_url must not contain a query or fragment",
            ));
        }
        if !base.path().ends_with('/') {
            let path = format!("{}/", base.path());
            base.set_path(&path);
        }

        let client = Client::builder()
            .timeout(Duration::from_secs(timeout_seconds))
            .connect_timeout(Duration::from_secs(timeout_seconds.min(10)))
            .pool_idle_timeout(Duration::from_secs(90))
            .pool_max_idle_per_host(max_concurrent_requests.min(32))
            .tcp_nodelay(true)
            .build()
            .map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "HTTP client initialization failed: {}",
                    err.without_url()
                ))
            })?;

        Ok(Self {
            base_url: base,
            token,
            client,
            request_slots: Arc::new(Semaphore::new(max_concurrent_requests)),
        })
    }

    /// Make one bounded request. Calls above the configured in-flight limit fail fast.
    fn call<'py>(
        &self,
        py: Python<'py>,
        method: String,
        payload: &Bound<'py, PyDict>,
    ) -> PyResult<Bound<'py, PyAny>> {
        if method.is_empty() || !method.bytes().all(|b| b.is_ascii_alphanumeric()) {
            return Err(PyValueError::new_err(
                "method must contain only ASCII letters and digits",
            ));
        }

        let body: Value = pythonize::depythonize(payload).map_err(|err| {
            PyValueError::new_err(format!("payload must be JSON-compatible: {err}"))
        })?;
        let mut url = self.base_url.clone();
        {
            let mut segments = url
                .path_segments_mut()
                .map_err(|_| PyValueError::new_err("base_url cannot be used as an API base"))?;
            segments.pop_if_empty();
            segments.push(&self.token);
            segments.push(&method);
        }

        // Acquire before creating the Python awaitable: overload is rejected immediately,
        // so Webuka never accumulates an unbounded queue of waiting request futures.
        let permit = Arc::clone(&self.request_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka request capacity reached; retry after an active request completes",
                )
            })?;
        let client = self.client.clone();

        pyo3_async_runtimes::tokio::future_into_py(py, async move {
            let _permit = permit;
            let response = client
                .post(url)
                .json(&body)
                .send()
                .await
                .map_err(|err| {
                    PyRuntimeError::new_err(format!(
                        "Rubika API transport error: {}",
                        err.without_url()
                    ))
                })?;

            let status = response.status();
            let value: Value = response.json().await.map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "Rubika API returned invalid JSON (HTTP {status}): {}",
                    err.without_url()
                ))
            })?;

            if !status.is_success() {
                return Err(PyRuntimeError::new_err(format!(
                    "Rubika API HTTP error: {status}"
                )));
            }
            if let Some(api_status) = value.get("status").and_then(Value::as_str) {
                if api_status != "OK" {
                    let detail = value
                        .get("status_det")
                        .and_then(Value::as_str)
                        .unwrap_or("API request rejected");
                    return Err(PyRuntimeError::new_err(format!(
                        "Rubika API error ({api_status}): {detail}"
                    )));
                }
            }

            Python::attach(|py| {
                pythonize::pythonize(py, &value)
                    .map(|obj| obj.unbind())
                    .map_err(|err| {
                        PyRuntimeError::new_err(format!("Could not convert API response: {err}"))
                    })
            })
        })
    }

    fn available_request_slots(&self) -> usize {
        self.request_slots.available_permits()
    }
}

#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<NativeClient>()?;
    module.add_function(wrap_pyfunction!(version, module)?)?;
    Ok(())
}
