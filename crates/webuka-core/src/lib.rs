use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::PyDict;
use reqwest::Client;
use serde_json::Value;
use std::time::Duration;

#[pyclass]
struct NativeClient {
    token: String,
    base_url: String,
    client: Client,
}

#[pymethods]
impl NativeClient {
    #[new]
    #[pyo3(signature = (token, base_url = "https://botapi.rubika.ir/v3", timeout_seconds = 30))]
    fn new(token: String, base_url: &str, timeout_seconds: u64) -> PyResult<Self> {
        if token.trim().is_empty() {
            return Err(PyValueError::new_err(
                "A non-empty Rubika bot token is required",
            ));
        }
        if timeout_seconds == 0 {
            return Err(PyValueError::new_err(
                "timeout_seconds must be greater than zero",
            ));
        }
        let client = Client::builder()
            .timeout(Duration::from_secs(timeout_seconds))
            .pool_idle_timeout(Duration::from_secs(90))
            .pool_max_idle_per_host(16)
            .tcp_nodelay(true)
            .build()
            .map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "HTTP client initialization failed: {}",
                    err.without_url()
                ))
            })?;
        Ok(Self {
            token,
            base_url: base_url.trim_end_matches('/').to_owned(),
            client,
        })
    }

    /// Execute a Rubika Bot API method using the shared pooled HTTP client.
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
            PyValueError::new_err(format!("Invalid JSON-compatible payload: {err}"))
        })?;
        let url = format!("{}/{}/{}", self.base_url, self.token, method);
        let client = self.client.clone();

        pyo3_async_runtimes::tokio::future_into_py(py, async move {
            let response = client.post(url).json(&body).send().await.map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "Rubika API transport error: {}",
                    err.without_url()
                ))
            })?;
            let value: Value = response.json().await.map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "Rubika API returned invalid JSON: {}",
                    err.without_url()
                ))
            })?;
            Python::with_gil(|py| {
                pythonize::pythonize(py, &value)
                    .map(|obj| obj.unbind())
                    .map_err(|err| {
                        PyRuntimeError::new_err(format!("Could not convert API response: {err}"))
                    })
            })
        })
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
