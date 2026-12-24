use futures_util::StreamExt;
use pyo3::exceptions::{PyRuntimeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyDict, PyList};
use reqwest::multipart::{Form, Part};
use reqwest::{Body, Client, Url};
use serde_json::Value;
use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap, HashSet};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Arc;
use std::time::{Duration, SystemTime};
use tokio::io::{AsyncReadExt, AsyncSeekExt, AsyncWriteExt};
use tokio::sync::{Mutex, Semaphore};
use tokio::time::Instant;
use tokio_util::io::ReaderStream;

fn checked_download_size(current: usize, chunk_len: usize, limit: usize) -> Option<usize> {
    let next = current.checked_add(chunk_len)?;
    (next <= limit).then_some(next)
}

async fn write_download_chunk<W>(writer: &mut W, chunk: &[u8]) -> std::io::Result<()>
where
    W: tokio::io::AsyncWrite + Unpin,
{
    writer.write_all(chunk).await
}

async fn flush_download_file<W>(writer: &mut W) -> std::io::Result<()>
where
    W: tokio::io::AsyncWrite + Unpin,
{
    writer.flush().await
}

async fn sync_download_file<F>(sync: F) -> std::io::Result<()>
where
    F: std::future::Future<Output = std::io::Result<()>>,
{
    sync.await
}

fn publish_download_file_sync(temporary: &Path, destination: &Path) -> std::io::Result<()> {
    std::fs::hard_link(temporary, destination)?;
    // The destination is now a complete hard link. Temporary-name removal is
    // best-effort; the owned guard performs a final cleanup on this worker.
    let _ = std::fs::remove_file(temporary);
    Ok(())
}

async fn publish_download_file_with<F>(
    temporary: PathBuf,
    destination: PathBuf,
    guard: TemporaryDownloadFile,
    publish: F,
    completed: Option<tokio::sync::oneshot::Sender<()>>,
) -> std::io::Result<()>
where
    F: FnOnce(&Path, &Path) -> std::io::Result<()> + Send + 'static,
{
    tokio::task::spawn_blocking(move || {
        let result = publish(&temporary, &destination);
        // Keep ownership with the blocking operation. If the caller cancels its
        // JoinHandle, this task still completes and then cleans its own temp file.
        drop(guard);
        if let Some(completed) = completed {
            let _ = completed.send(());
        }
        result
    })
    .await
    .map_err(|error| std::io::Error::other(format!("download publication task failed: {error}")))?
}

async fn publish_download_file(
    temporary: PathBuf,
    destination: PathBuf,
    guard: TemporaryDownloadFile,
) -> std::io::Result<()> {
    publish_download_file_with(
        temporary,
        destination,
        guard,
        publish_download_file_sync,
        None,
    )
    .await
}

struct TemporaryDownloadFile {
    path: PathBuf,
    owns_file: bool,
}

impl TemporaryDownloadFile {
    fn new(path: PathBuf) -> Self {
        Self {
            path,
            owns_file: false,
        }
    }

    fn create_new(&mut self) -> std::io::Result<std::fs::File> {
        let file = std::fs::OpenOptions::new()
            .write(true)
            .create_new(true)
            .open(&self.path)?;
        // Keep creation and ownership registration in one synchronous operation.
        self.owns_file = true;
        Ok(file)
    }
}

impl Drop for TemporaryDownloadFile {
    fn drop(&mut self) {
        // Never remove a path unless create_new succeeded and this transfer owns it.
        // Drop still runs when the enclosing Tokio future is cancelled.
        if self.owns_file {
            let _ = std::fs::remove_file(&self.path);
        }
    }
}

static TEMP_FILE_SEQUENCE: AtomicU64 = AtomicU64::new(0);
static RETRY_JITTER_SEQUENCE: AtomicU64 = AtomicU64::new(0);

/// Apply equal jitter while keeping the delay within the exponential backoff cap.
fn jittered_retry_delay(base: Duration) -> Duration {
    if base.is_zero() {
        return base;
    }
    let clock = SystemTime::now()
        .duration_since(SystemTime::UNIX_EPOCH)
        .unwrap_or_default()
        .as_nanos() as u64;
    let sequence = RETRY_JITTER_SEQUENCE.fetch_add(1, Ordering::Relaxed);
    let mut value = clock ^ sequence.wrapping_mul(0x9E37_79B9_7F4A_7C15);
    value ^= value >> 12;
    value ^= value << 25;
    value ^= value >> 27;
    let fraction = (value.wrapping_mul(0x2545_F491_4F6C_DD1D) % 500_001) as f64 / 1_000_000.0;
    base.mul_f64(0.5 + fraction)
}

fn infer_content_type(path: &Path) -> &'static str {
    let extension = path
        .extension()
        .and_then(|value| value.to_str())
        .unwrap_or_default()
        .to_ascii_lowercase();
    match extension.as_str() {
        "txt" | "log" | "md" | "csv" => "text/plain",
        "html" | "htm" => "text/html",
        "css" => "text/css",
        "js" | "mjs" => "text/javascript",
        "json" => "application/json",
        "pdf" => "application/pdf",
        "xml" => "application/xml",
        "zip" => "application/zip",
        "gz" => "application/gzip",
        "tar" => "application/x-tar",
        "7z" => "application/x-7z-compressed",
        "rar" => "application/vnd.rar",
        "doc" => "application/msword",
        "docx" => "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "xls" => "application/vnd.ms-excel",
        "xlsx" => "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "ppt" => "application/vnd.ms-powerpoint",
        "pptx" => "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "png" => "image/png",
        "jpg" | "jpeg" => "image/jpeg",
        "gif" => "image/gif",
        "webp" => "image/webp",
        "bmp" => "image/bmp",
        "svg" => "image/svg+xml",
        "ico" => "image/vnd.microsoft.icon",
        "mp3" => "audio/mpeg",
        "m4a" => "audio/mp4",
        "ogg" | "oga" => "audio/ogg",
        "wav" => "audio/wav",
        "flac" => "audio/flac",
        "opus" => "audio/opus",
        "mp4" | "m4v" => "video/mp4",
        "mkv" => "video/x-matroska",
        "mov" => "video/quicktime",
        "webm" => "video/webm",
        "avi" => "video/x-msvideo",
        "3gp" => "video/3gpp",
        "ttf" => "font/ttf",
        "otf" => "font/otf",
        "woff" => "font/woff",
        "woff2" => "font/woff2",
        _ => "application/octet-stream",
    }
}

fn sniff_content_type(header: &[u8]) -> Option<&'static str> {
    if header.starts_with(b"\x89PNG\r\n\x1a\n") {
        return Some("image/png");
    }
    if header.starts_with(b"\xff\xd8\xff") {
        return Some("image/jpeg");
    }
    if header.starts_with(b"GIF87a") || header.starts_with(b"GIF89a") {
        return Some("image/gif");
    }
    if header.starts_with(b"%PDF-") {
        return Some("application/pdf");
    }
    if header.starts_with(b"PK\x03\x04")
        || header.starts_with(b"PK\x05\x06")
        || header.starts_with(b"PK\x07\x08")
    {
        return Some("application/zip");
    }
    if header.starts_with(b"\x1f\x8b") {
        return Some("application/gzip");
    }
    if header.starts_with(b"Rar!\x1a\x07") {
        return Some("application/vnd.rar");
    }
    if header.starts_with(b"7z\xbc\xaf\x27\x1c") {
        return Some("application/x-7z-compressed");
    }
    if header.starts_with(b"fLaC") {
        return Some("audio/flac");
    }
    if header.starts_with(b"OggS") {
        return Some("audio/ogg");
    }
    if header.starts_with(b"ID3") {
        return Some("audio/mpeg");
    }
    if header.len() >= 12 && &header[..4] == b"RIFF" {
        if &header[8..12] == b"WAVE" {
            return Some("audio/wav");
        }
        if &header[8..12] == b"WEBP" {
            return Some("image/webp");
        }
        if &header[8..12] == b"AVI " {
            return Some("video/x-msvideo");
        }
    }
    if header.len() >= 12 && &header[4..8] == b"ftyp" {
        return Some("video/mp4");
    }
    if header.starts_with(b"\x00\x00\x01\x00") {
        return Some("image/vnd.microsoft.icon");
    }
    None
}

fn infer_upload_content_type(path: &Path, header: &[u8]) -> &'static str {
    sniff_content_type(header).unwrap_or_else(|| infer_content_type(path))
}

fn is_loopback_host(url: &Url) -> bool {
    matches!(url.host_str(), Some("localhost" | "127.0.0.1" | "[::1]"))
}

fn redirect_is_allowed(previous: &[Url], next: &Url) -> bool {
    if !next.username().is_empty() || next.password().is_some() {
        return false;
    }
    if next.scheme() == "https" {
        return true;
    }
    let initial_local_http = previous
        .first()
        .is_some_and(|initial| initial.scheme() == "http" && is_loopback_host(initial));
    next.scheme() == "http" && initial_local_http && is_loopback_host(next)
}

const TRANSFER_TOTAL_TIMEOUT_SECONDS: f64 = 300.0;
const TRANSFER_IDLE_TIMEOUT: Duration = Duration::from_secs(30);

fn build_http_client(
    timeout_seconds: f64,
    max_concurrent_requests: usize,
    allow_cross_origin_https: bool,
) -> PyResult<Client> {
    Client::builder()
        .redirect(reqwest::redirect::Policy::custom(move |attempt| {
            if attempt.previous().len() >= 10 {
                return attempt.stop();
            }
            // API calls and uploads are never redirected: even a same-origin
            // 307/308 can replay a side-effecting request after ambiguous delivery.
            // Only downloads may follow the explicitly constrained HTTPS CDN policy.
            let allowed =
                allow_cross_origin_https && redirect_is_allowed(attempt.previous(), attempt.url());
            if allowed {
                attempt.follow()
            } else {
                attempt.stop()
            }
        }))
        .timeout(Duration::from_secs_f64(timeout_seconds))
        .connect_timeout(Duration::from_secs_f64(timeout_seconds.min(10.0)))
        .pool_idle_timeout(Duration::from_secs(90))
        .pool_max_idle_per_host(max_concurrent_requests.min(32))
        .tcp_nodelay(true)
        .build()
        .map_err(|err| {
            PyRuntimeError::new_err(format!(
                "HTTP client initialization failed: {}",
                err.without_url()
            ))
        })
}

async fn wait_for_rate_slot(rate_gate: &Arc<Mutex<Instant>>, interval: Option<Duration>) {
    if let Some(interval) = interval {
        // Keep the reservation lock while waiting. If this future is cancelled,
        // the mutex guard is dropped without advancing the next allowed slot.
        // This prevents cancelled requests from leaving artificial rate-limit gaps.
        let mut next_allowed = rate_gate.lock().await;
        let now = Instant::now();
        if *next_allowed > now {
            tokio::time::sleep_until(*next_allowed).await;
        }
        *next_allowed = Instant::now() + interval;
    }
}

fn is_safe_read_method(method: &str) -> bool {
    matches!(
        method,
        "getMe"
            | "getChat"
            | "getChatMember"
            | "getChatMembers"
            | "getChatAdmins"
            | "getChatMemberCount"
            | "getFile"
    )
}

struct NativeClient {
    base_url: Url,
    token: String,
    client: Client,
    upload_client: Client,
    download_client: Client,
    request_slots: Arc<Semaphore>,
    transfer_slots: Arc<Semaphore>,
    rate_limit_interval: Option<Duration>,
    rate_gate: Arc<Mutex<Instant>>,
    max_response_bytes: usize,
    max_upload_bytes: usize,
    api_max_retries: u8,
    api_retry_initial_delay: Duration,
    api_retry_max_delay: Duration,
    api_retry_max_after: Duration,
}

#[pymethods]
impl NativeClient {
    #[new]
    #[pyo3(signature = (token, base_url = "https://botapi.rubika.ir/v3", timeout_seconds = 30.0, max_concurrent_requests = 16, max_requests_per_second = 0.0, max_response_bytes = 4194304, max_upload_bytes = 52428800, max_concurrent_transfers = 4, api_max_retries = 3, api_retry_initial_delay = 0.5, api_retry_max_delay = 8.0, api_retry_max_after = 30.0))]
    fn new(
        token: String,
        base_url: &str,
        timeout_seconds: f64,
        max_concurrent_requests: usize,
        max_requests_per_second: f64,
        max_response_bytes: usize,
        max_upload_bytes: usize,
        max_concurrent_transfers: usize,
        api_max_retries: u8,
        api_retry_initial_delay: f64,
        api_retry_max_delay: f64,
        api_retry_max_after: f64,
    ) -> PyResult<Self> {
        if token.trim().is_empty() {
            return Err(PyValueError::new_err("token must not be empty"));
        }
        if token.contains('/') || token.contains('?') || token.contains('#') {
            return Err(PyValueError::new_err(
                "token contains invalid URL characters",
            ));
        }
        if !timeout_seconds.is_finite() || timeout_seconds <= 0.0 || timeout_seconds > 31_536_000.0
        {
            return Err(PyValueError::new_err(
                "timeout_seconds must be finite and between zero and one year",
            ));
        }
        if max_concurrent_requests == 0 {
            return Err(PyValueError::new_err(
                "max_concurrent_requests must be greater than zero",
            ));
        }
        if !max_requests_per_second.is_finite()
            || max_requests_per_second < 0.0
            || max_requests_per_second > 1_000_000.0
            || (max_requests_per_second > 0.0 && max_requests_per_second < 1.0 / 86_400.0)
        {
            return Err(PyValueError::new_err(
                "max_requests_per_second must be zero or between 1/day and 1,000,000/second",
            ));
        }
        if max_upload_bytes == 0 {
            return Err(PyValueError::new_err(
                "max_upload_bytes must be greater than zero",
            ));
        }
        if max_concurrent_transfers == 0 || max_concurrent_transfers > 1024 {
            return Err(PyValueError::new_err(
                "max_concurrent_transfers must be between 1 and 1024",
            ));
        }
        if max_response_bytes == 0 {
            return Err(PyValueError::new_err(
                "max_response_bytes must be greater than zero",
            ));
        }
        if api_max_retries > 10 {
            return Err(PyValueError::new_err(
                "api_max_retries must be between 0 and 10",
            ));
        }
        if !api_retry_initial_delay.is_finite()
            || api_retry_initial_delay <= 0.0
            || api_retry_initial_delay > 60.0
        {
            return Err(PyValueError::new_err(
                "api_retry_initial_delay must be finite and between 0 and 60 seconds",
            ));
        }
        if !api_retry_max_delay.is_finite()
            || api_retry_max_delay < api_retry_initial_delay
            || api_retry_max_delay > 300.0
        {
            return Err(PyValueError::new_err(
                "api_retry_max_delay must be finite, at least the initial delay, and at most 300 seconds",
            ));
        }
        if !api_retry_max_after.is_finite()
            || api_retry_max_after < 0.0
            || api_retry_max_after > 300.0
        {
            return Err(PyValueError::new_err(
                "api_retry_max_after must be finite and between 0 and 300 seconds",
            ));
        }

        let mut base = Url::parse(base_url)
            .map_err(|_| PyValueError::new_err("base_url must be a valid absolute URL"))?;
        let local_http = is_loopback_host(&base);
        if base.scheme() != "https" && !(base.scheme() == "http" && local_http) {
            return Err(PyValueError::new_err(
                "base_url must use HTTPS (HTTP is allowed only for localhost tests)",
            ));
        }
        if !base.username().is_empty() || base.password().is_some() {
            return Err(PyValueError::new_err(
                "base_url must not contain embedded credentials",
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

        // API calls keep the caller's timeout. File transfers get a longer total
        // budget so large files on slow connections are not cut off by API timing.
        let client = build_http_client(timeout_seconds, max_concurrent_requests, false)?;
        let upload_client = build_http_client(
            TRANSFER_TOTAL_TIMEOUT_SECONDS,
            max_concurrent_requests,
            false,
        )?;
        // Downloads carry no API payload and may legitimately redirect to a CDN.
        let download_client = build_http_client(
            TRANSFER_TOTAL_TIMEOUT_SECONDS,
            max_concurrent_requests,
            true,
        )?;

        let rate_limit_interval = if max_requests_per_second == 0.0 {
            None
        } else {
            Some(Duration::from_secs_f64(1.0 / max_requests_per_second))
        };

        Ok(Self {
            base_url: base,
            token,
            client,
            upload_client,
            download_client,
            request_slots: Arc::new(Semaphore::new(max_concurrent_requests)),
            transfer_slots: Arc::new(Semaphore::new(max_concurrent_transfers)),
            rate_limit_interval,
            rate_gate: Arc::new(Mutex::new(Instant::now())),
            max_response_bytes,
            max_upload_bytes,
            api_max_retries,
            api_retry_initial_delay: Duration::from_secs_f64(api_retry_initial_delay),
            api_retry_max_delay: Duration::from_secs_f64(api_retry_max_delay),
            api_retry_max_after: Duration::from_secs_f64(api_retry_max_after),
        })
    }

    /// Make one bounded request. Overload is rejected before an awaitable is allocated.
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

        let permit = Arc::clone(&self.request_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka request capacity reached; retry after an active request completes",
                )
            })?;
        let client = self.client.clone();
        let rate_gate = Arc::clone(&self.rate_gate);
        let rate_limit_interval = self.rate_limit_interval;
        let max_response_bytes = self.max_response_bytes;
        let api_max_retries = self.api_max_retries;
        let api_retry_initial_delay = self.api_retry_initial_delay;
        let api_retry_max_delay = self.api_retry_max_delay;
        let api_retry_max_after = self.api_retry_max_after;

        pyo3_async_runtimes::tokio::future_into_py(py, async move {
            let _permit = permit;

            let retry_safe = is_safe_read_method(&method);
            let mut attempts = 0_u8;
            let mut backoff = api_retry_initial_delay;
            let (response_body, status) = loop {
                wait_for_rate_slot(&rate_gate, rate_limit_interval).await;

                let response = match client.post(url.clone()).json(&body).send().await {
                    Ok(response) => response,
                    Err(err) => {
                        let transient_transport = err.is_timeout() || err.is_connect();
                        if retry_safe && transient_transport && attempts < api_max_retries {
                            tokio::time::sleep(jittered_retry_delay(backoff)).await;
                            attempts += 1;
                            backoff = (backoff * 2).min(api_retry_max_delay);
                            continue;
                        }
                        return Err(PyRuntimeError::new_err(format!(
                            "Rubika API transport error: {}",
                            err.without_url()
                        )));
                    }
                };

                let status = response.status();
                if !status.is_success() {
                    let retryable_status =
                        matches!(status.as_u16(), 408 | 425 | 429) || status.is_server_error();
                    let retry_after_header = response
                        .headers()
                        .get(reqwest::header::RETRY_AFTER)
                        .and_then(|value| value.to_str().ok())
                        .map(str::trim);
                    let retry_delay = retry_after_header.and_then(|value| {
                        value
                            .parse::<u64>()
                            .ok()
                            .map(Duration::from_secs)
                            .or_else(|| {
                                httpdate::parse_http_date(value).ok().and_then(|deadline| {
                                    deadline.duration_since(SystemTime::now()).ok()
                                })
                            })
                    });
                    let retry_after_metadata = retry_delay
                        .map(|delay| format!("; Retry-After-Seconds: {:.3}", delay.as_secs_f64()))
                        .unwrap_or_default();

                    if retry_safe && retryable_status && attempts < api_max_retries {
                        // Never retry earlier than a valid server-provided Retry-After.
                        // If it exceeds our configured wait budget, return the HTTP error.
                        if retry_delay.is_some_and(|delay| delay > api_retry_max_after) {
                            return Err(PyRuntimeError::new_err(format!(
                                "Rubika API HTTP error: {status}{retry_after_metadata}"
                            )));
                        }
                        drop(response);
                        tokio::time::sleep(
                            retry_delay.unwrap_or_else(|| jittered_retry_delay(backoff)),
                        )
                        .await;
                        attempts += 1;
                        backoff = (backoff * 2).min(api_retry_max_delay);
                        continue;
                    }

                    return Err(PyRuntimeError::new_err(format!(
                        "Rubika API HTTP error: {status}{retry_after_metadata}"
                    )));
                }

                if response
                    .content_length()
                    .is_some_and(|length| length > max_response_bytes as u64)
                {
                    return Err(PyRuntimeError::new_err(format!(
                        "Rubika API response exceeded configured limit of {max_response_bytes} bytes"
                    )));
                }

                let mut stream = response.bytes_stream();
                let mut response_body = Vec::with_capacity(16 * 1024);
                let mut stream_failed = None;
                while let Some(chunk) = stream.next().await {
                    match chunk {
                        Ok(chunk) => {
                            if response_body.len().saturating_add(chunk.len()) > max_response_bytes
                            {
                                return Err(PyRuntimeError::new_err(format!(
                                    "Rubika API response exceeded configured limit of {max_response_bytes} bytes"
                                )));
                            }
                            response_body.extend_from_slice(&chunk);
                        }
                        Err(err) => {
                            stream_failed = Some(err);
                            break;
                        }
                    }
                }

                if let Some(err) = stream_failed {
                    if retry_safe && attempts < api_max_retries {
                        tokio::time::sleep(jittered_retry_delay(backoff)).await;
                        attempts += 1;
                        backoff = (backoff * 2).min(api_retry_max_delay);
                        continue;
                    }
                    return Err(PyRuntimeError::new_err(format!(
                        "Rubika API response stream failed: {}",
                        err.without_url()
                    )));
                }

                break (response_body, status);
            };

            let value: Value = serde_json::from_slice(&response_body).map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "Rubika API returned invalid JSON (HTTP {status}): {err}"
                ))
            })?;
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

    /// Upload a file as multipart/form-data without buffering the whole file in memory.
    #[pyo3(signature = (upload_url, file_path, file_name = None, content_type = None, progress_callback = None))]
    fn upload_file<'py>(
        &self,
        py: Python<'py>,
        upload_url: String,
        file_path: String,
        file_name: Option<String>,
        content_type: Option<String>,
        progress_callback: Option<Py<PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let url = Url::parse(&upload_url)
            .map_err(|_| PyValueError::new_err("upload_url must be a valid absolute URL"))?;
        let local_http = is_loopback_host(&url);
        if url.scheme() != "https" && !(url.scheme() == "http" && local_http) {
            return Err(PyValueError::new_err("upload_url must use HTTPS"));
        }
        if !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() {
            return Err(PyValueError::new_err(
                "upload_url must not contain embedded credentials or a fragment",
            ));
        }
        let path = PathBuf::from(file_path);
        let name = file_name
            .or_else(|| {
                path.file_name()
                    .and_then(|part| part.to_str())
                    .map(str::to_owned)
            })
            .ok_or_else(|| PyValueError::new_err("file_path must include a valid file name"))?;
        if name.trim().is_empty() || name.contains('\r') || name.contains('\n') {
            return Err(PyValueError::new_err(
                "file_name must be non-empty and contain no line breaks",
            ));
        }
        if content_type.as_ref().is_some_and(|value| {
            value.trim().is_empty() || value.contains('\r') || value.contains('\n')
        }) {
            return Err(PyValueError::new_err(
                "content_type must be a valid MIME type",
            ));
        }
        let transfer_permit = Arc::clone(&self.transfer_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka transfer capacity reached; retry after an active transfer completes",
                )
            })?;
        let permit = Arc::clone(&self.request_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka request capacity reached; retry after an active request completes",
                )
            })?;
        let client = self.upload_client.clone();
        let rate_gate = Arc::clone(&self.rate_gate);
        let rate_limit_interval = self.rate_limit_interval;
        let limit = self.max_upload_bytes;
        pyo3_async_runtimes::tokio::future_into_py(py, async move {
            let _transfer_permit = transfer_permit;
            let _permit = permit;
            let file = tokio::fs::File::open(&path).await.map_err(|err| {
                PyRuntimeError::new_err(format!("Could not open upload file: {err}"))
            })?;
            let metadata = file.metadata().await.map_err(|err| {
                PyRuntimeError::new_err(format!("Could not inspect upload file: {err}"))
            })?;
            let size = metadata.len();
            if size > limit as u64 {
                return Err(PyRuntimeError::new_err(format!(
                    "Upload file is {size} bytes; configured maximum is {limit} bytes"
                )));
            }
            let mut file = file;
            let mut header = [0_u8; 512];
            let header_len = file.read(&mut header).await.map_err(|err| {
                PyRuntimeError::new_err(format!("Could not inspect upload file signature: {err}"))
            })?;
            file.seek(std::io::SeekFrom::Start(0))
                .await
                .map_err(|err| {
                    PyRuntimeError::new_err(format!("Could not rewind upload file: {err}"))
                })?;
            let detected_content_type = infer_upload_content_type(&path, &header[..header_len]);
            let content_type = content_type.unwrap_or_else(|| detected_content_type.to_owned());
            let mut uploaded = 0_u64;
            let callback_failure = Arc::new(std::sync::Mutex::new(None::<String>));
            let stream_callback_failure = Arc::clone(&callback_failure);
            let progress_stream =
                ReaderStream::new(file.take(size)).map(move |chunk| match chunk {
                    Ok(bytes) => {
                        uploaded = uploaded.saturating_add(bytes.len() as u64);
                        if let Some(callback) = progress_callback.as_ref() {
                            let callback_result = Python::attach(|py| {
                                callback.call1(py, (uploaded, size)).map(|_| ())
                            });
                            if let Err(err) = callback_result {
                                let message = err.to_string();
                                if let Ok(mut failure) = stream_callback_failure.lock() {
                                    *failure = Some(message.clone());
                                }
                                return Err(std::io::Error::other(format!(
                                    "Upload progress callback failed: {message}"
                                )));
                            }
                        }
                        Ok(bytes)
                    }
                    Err(err) => Err(err),
                });
            let body = Body::wrap_stream(progress_stream);
            let part = Part::stream_with_length(body, size)
                .file_name(name)
                .mime_str(&content_type)
                .map_err(|err| {
                    PyRuntimeError::new_err(format!("Invalid upload MIME type: {err}"))
                })?;
            let form = Form::new().part("file", part);
            // Reserve a rate slot only after local validation and request construction.
            wait_for_rate_slot(&rate_gate, rate_limit_interval).await;
            let response = client
                .post(url)
                .multipart(form)
                .send()
                .await
                .map_err(|err| {
                    let callback_message = callback_failure
                        .lock()
                        .ok()
                        .and_then(|failure| failure.clone());
                    if let Some(message) = callback_message {
                        PyRuntimeError::new_err(format!(
                            "Upload progress callback failed: {message}"
                        ))
                    } else {
                        PyRuntimeError::new_err(format!(
                            "Rubika upload transport error: {}",
                            err.without_url()
                        ))
                    }
                })?;
            let status = response.status();
            if response
                .content_length()
                .is_some_and(|length| length > 1024 * 1024)
            {
                return Err(PyRuntimeError::new_err(
                    "Upload server response exceeded 1 MiB",
                ));
            }
            let mut stream = response.bytes_stream();
            let mut bytes = Vec::with_capacity(4096);
            loop {
                let next_chunk = tokio::time::timeout(TRANSFER_IDLE_TIMEOUT, stream.next())
                    .await
                    .map_err(|_| {
                        PyRuntimeError::new_err(
                            "Upload response stream timed out while waiting for the next chunk",
                        )
                    })?;
                let Some(chunk) = next_chunk else { break };
                let chunk = chunk.map_err(|err| {
                    PyRuntimeError::new_err(format!(
                        "Upload response stream failed: {}",
                        err.without_url()
                    ))
                })?;
                if bytes.len().saturating_add(chunk.len()) > 1024 * 1024 {
                    return Err(PyRuntimeError::new_err(
                        "Upload server response exceeded 1 MiB",
                    ));
                }
                bytes.extend_from_slice(&chunk);
            }
            if !status.is_success() {
                return Err(PyRuntimeError::new_err(format!(
                    "Upload server HTTP error: {status}"
                )));
            }
            let value: Value = serde_json::from_slice(&bytes).map_err(|err| {
                PyRuntimeError::new_err(format!("Upload server returned invalid JSON: {err}"))
            })?;
            Python::attach(|py| {
                pythonize::pythonize(py, &value)
                    .map(|obj| obj.unbind())
                    .map_err(|err| {
                        PyRuntimeError::new_err(format!("Could not convert upload response: {err}"))
                    })
            })
        })
    }

    /// Download a file to disk using bounded-memory streaming and a temporary file.
    #[pyo3(signature = (download_url, destination, max_bytes = None, progress_callback = None))]
    fn download_file<'py>(
        &self,
        py: Python<'py>,
        download_url: String,
        destination: String,
        max_bytes: Option<usize>,
        progress_callback: Option<Py<PyAny>>,
    ) -> PyResult<Bound<'py, PyAny>> {
        let url = Url::parse(&download_url)
            .map_err(|_| PyValueError::new_err("download_url must be a valid absolute URL"))?;
        let local_http = is_loopback_host(&url);
        if url.scheme() != "https" && !(url.scheme() == "http" && local_http) {
            return Err(PyValueError::new_err("download_url must use HTTPS"));
        }
        if !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() {
            return Err(PyValueError::new_err(
                "download_url must not contain embedded credentials or a fragment",
            ));
        }
        let destination = PathBuf::from(destination);
        let limit = max_bytes.unwrap_or(self.max_upload_bytes);
        if limit == 0 {
            return Err(PyValueError::new_err("max_bytes must be greater than zero"));
        }
        let transfer_permit = Arc::clone(&self.transfer_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka transfer capacity reached; retry after an active transfer completes",
                )
            })?;
        let permit = Arc::clone(&self.request_slots)
            .try_acquire_owned()
            .map_err(|_| {
                PyRuntimeError::new_err(
                    "Webuka request capacity reached; retry after an active request completes",
                )
            })?;
        let client = self.download_client.clone();
        let rate_gate = Arc::clone(&self.rate_gate);
        let rate_limit_interval = self.rate_limit_interval;

        pyo3_async_runtimes::tokio::future_into_py(py, async move {
            let _transfer_permit = transfer_permit;
            let _permit = permit;
            let parent = destination
                .parent()
                .filter(|p| !p.as_os_str().is_empty())
                .unwrap_or(Path::new("."));
            tokio::fs::create_dir_all(parent).await.map_err(|err| {
                PyRuntimeError::new_err(format!("Could not create download directory: {err}"))
            })?;
            match tokio::fs::symlink_metadata(&destination).await {
                Ok(_) => {
                    return Err(PyRuntimeError::new_err(
                        "Download destination already exists; choose a new path",
                    ));
                }
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => {}
                Err(err) => {
                    return Err(PyRuntimeError::new_err(format!(
                        "Could not inspect download destination: {err}"
                    )));
                }
            }
            let file_name = destination
                .file_name()
                .and_then(|part| part.to_str())
                .unwrap_or("download");
            let sequence = TEMP_FILE_SEQUENCE.fetch_add(1, Ordering::Relaxed);
            let temporary = parent.join(format!(
                ".{file_name}.webuka-{}-{sequence}.part",
                std::process::id()
            ));

            // RAII cleanup is required because cancellation drops this future before
            // the normal async error-cleanup path can run.
            let mut temporary_guard = TemporaryDownloadFile::new(temporary.clone());
            let result: PyResult<String> = async {
                // Local destination checks happen before consuming a network rate slot.
                wait_for_rate_slot(&rate_gate, rate_limit_interval).await;
                let response = client.get(url).send().await.map_err(|err| {
                    PyRuntimeError::new_err(format!(
                        "Rubika download transport error: {}",
                        err.without_url()
                    ))
                })?;
                let status = response.status();
                if !status.is_success() {
                    return Err(PyRuntimeError::new_err(format!(
                        "Download server HTTP error: {status}"
                    )));
                }
                if response
                    .content_length()
                    .is_some_and(|length| length > limit as u64)
                {
                    return Err(PyRuntimeError::new_err(format!(
                        "Download exceeds configured limit of {limit} bytes"
                    )));
                }
                // Create the path synchronously so ownership is recorded in the
                // same poll that creates it. Cancelling an async open future after
                // the OS creates the file but before it returns could otherwise
                // leave an unowned temporary file behind.
                let std_file = temporary_guard.create_new().map_err(|err| {
                    PyRuntimeError::new_err(format!(
                        "Could not create temporary download file: {err}"
                    ))
                })?;
                let mut file = tokio::fs::File::from_std(std_file);
                let total = response.content_length().unwrap_or(0);
                let mut stream = response.bytes_stream();
                let mut written: usize = 0;
                loop {
                    let next_chunk = tokio::time::timeout(TRANSFER_IDLE_TIMEOUT, stream.next())
                        .await
                        .map_err(|_| {
                            PyRuntimeError::new_err(
                                "Download response stream timed out while waiting for the next chunk",
                            )
                        })?;
                    let Some(chunk) = next_chunk else { break };
                    let chunk = chunk.map_err(|err| {
                        PyRuntimeError::new_err(format!(
                            "Download response stream failed: {}",
                            err.without_url()
                        ))
                    })?;
                    written = checked_download_size(written, chunk.len(), limit).ok_or_else(|| {
                        PyRuntimeError::new_err(format!(
                            "Download exceeds configured limit of {limit} bytes"
                        ))
                    })?;
                    write_download_chunk(&mut file, &chunk).await.map_err(|err| {
                        PyRuntimeError::new_err(format!("Could not write download file: {err}"))
                    })?;
                    if let Some(callback) = progress_callback.as_ref() {
                        Python::attach(|py| {
                            callback.call1(py, (written as u64, total)).map(|_| ())
                        }).map_err(|err| {
                            PyRuntimeError::new_err(format!(
                                "Download progress callback failed: {err}"
                            ))
                        })?;
                    }
                }
                flush_download_file(&mut file).await.map_err(|err| {
                    PyRuntimeError::new_err(format!("Could not flush download file: {err}"))
                })?;
                sync_download_file(file.sync_all()).await.map_err(|err| {
                    PyRuntimeError::new_err(format!("Could not sync download file: {err}"))
                })?;
                drop(file);
                // Hard-link creation is atomic and fails if another process created
                // the destination while the transfer was in progress. Unlike rename,
                // it never silently replaces an existing file on Unix or Windows.
                publish_download_file(
                    temporary.clone(),
                    destination.clone(),
                    temporary_guard,
                )
                    .await
                    .map_err(|err| {
                        PyRuntimeError::new_err(format!(
                            "Could not finalize download without replacing an existing file: {err}"
                        ))
                    })?;
                Ok(destination.to_string_lossy().to_string())
            }
            .await;
            result
        })
    }

    fn available_request_slots(&self) -> usize {
        self.request_slots.available_permits()
    }
}

/// Bounded, thread-safe ingress buffer for the native update dispatcher.
///
/// Python remains the public API layer; this primitive owns queue capacity,
/// FIFO ordering and close semantics without running handler code under the GIL.
#[pyclass]
struct NativeUpdateQueue {
    capacity: usize,
    items: std::sync::Mutex<std::collections::VecDeque<Value>>,
    closed: std::sync::atomic::AtomicBool,
}

#[pymethods]
impl NativeUpdateQueue {
    #[new]
    #[pyo3(signature = (capacity = 1024))]
    fn new(capacity: isize) -> PyResult<Self> {
        if capacity <= 0 || capacity > 1_000_000 {
            return Err(PyValueError::new_err(
                "capacity must be between 1 and 1,000,000",
            ));
        }
        let capacity = capacity as usize;
        Ok(Self {
            capacity,
            items: std::sync::Mutex::new(std::collections::VecDeque::with_capacity(
                capacity.min(4096),
            )),
            closed: std::sync::atomic::AtomicBool::new(false),
        })
    }

    /// Enqueue one JSON-compatible update. Returns false if full or closed.
    fn try_push(&self, update: &Bound<'_, PyDict>) -> PyResult<bool> {
        if self.closed.load(Ordering::Acquire) {
            return Ok(false);
        }
        let value: Value = pythonize::depythonize(update).map_err(|err| {
            PyValueError::new_err(format!("update must be JSON-compatible: {err}"))
        })?;
        let mut items = self
            .items
            .lock()
            .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?;
        if self.closed.load(Ordering::Acquire) || items.len() >= self.capacity {
            return Ok(false);
        }
        items.push_back(value);
        Ok(true)
    }

    /// Atomically enqueue a complete batch, or reject it without partial insertion.
    fn try_push_many(&self, updates: &Bound<'_, PyList>) -> PyResult<bool> {
        if self.closed.load(Ordering::Acquire) {
            return Ok(false);
        }
        let mut batch = Vec::with_capacity(updates.len());
        for update in updates.iter() {
            let value: Value = pythonize::depythonize(&update).map_err(|err| {
                PyValueError::new_err(format!("update must be JSON-compatible: {err}"))
            })?;
            if !value.is_object() {
                return Err(PyValueError::new_err("each update must be a JSON object"));
            }
            batch.push(value);
        }
        let mut items = self
            .items
            .lock()
            .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?;
        if self.closed.load(Ordering::Acquire)
            || batch.len() > self.capacity.saturating_sub(items.len())
        {
            return Ok(false);
        }
        items.extend(batch);
        Ok(true)
    }

    /// Remove the oldest update, or return None when currently empty.
    fn try_pop<'py>(&self, py: Python<'py>) -> PyResult<Option<Bound<'py, PyAny>>> {
        let value = self
            .items
            .lock()
            .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?
            .pop_front();
        value
            .map(|item| {
                pythonize::pythonize(py, &item).map_err(|err| {
                    PyRuntimeError::new_err(format!("Could not decode queued update: {err}"))
                })
            })
            .transpose()
    }

    /// Drain up to max_items updates in FIFO order in one Python boundary crossing.
    #[pyo3(signature = (max_items = None))]
    fn drain<'py>(
        &self,
        py: Python<'py>,
        max_items: Option<usize>,
    ) -> PyResult<Bound<'py, PyList>> {
        let values = {
            let mut items = self
                .items
                .lock()
                .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?;
            let count = max_items.unwrap_or(items.len()).min(items.len());
            items.drain(..count).collect::<Vec<_>>()
        };
        let result = PyList::empty(py);
        for value in values {
            let item = pythonize::pythonize(py, &value).map_err(|err| {
                PyRuntimeError::new_err(format!("Could not decode queued update: {err}"))
            })?;
            result.append(item)?;
        }
        Ok(result)
    }

    /// Drain updates grouped by chat in first-seen order, preserving FIFO within each group.
    fn drain_grouped<'py>(&self, py: Python<'py>) -> PyResult<Bound<'py, PyList>> {
        let values = {
            let mut items = self
                .items
                .lock()
                .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?;
            items.drain(..).collect::<Vec<_>>()
        };

        let mut group_positions = std::collections::HashMap::<String, usize>::new();
        let mut groups = Vec::<Vec<Value>>::new();
        for (index, update) in values.into_iter().enumerate() {
            let chat_id = update
                .get("chat_id")
                .or_else(|| update.get("inline_message").and_then(|v| v.get("chat_id")))
                .or_else(|| update.get("new_message").and_then(|v| v.get("chat_id")))
                .or_else(|| update.get("updated_message").and_then(|v| v.get("chat_id")))
                .and_then(|value| {
                    value
                        .as_str()
                        .map(str::to_owned)
                        .or_else(|| value.as_i64().map(|id| id.to_string()))
                        .or_else(|| value.as_u64().map(|id| id.to_string()))
                });
            let key = chat_id
                .map(|id| format!("chat:{id}"))
                .unwrap_or_else(|| format!("update:{index}"));
            let position = *group_positions.entry(key).or_insert_with(|| {
                groups.push(Vec::new());
                groups.len() - 1
            });
            groups[position].push(update);
        }

        let result = PyList::empty(py);
        for group in groups {
            let py_group = PyList::empty(py);
            for update in group {
                let item = pythonize::pythonize(py, &update).map_err(|err| {
                    PyRuntimeError::new_err(format!("Could not decode grouped update: {err}"))
                })?;
                py_group.append(item)?;
            }
            result.append(py_group)?;
        }
        Ok(result)
    }

    /// Stop accepting new updates. Already queued updates remain readable.
    fn close(&self) {
        self.closed.store(true, Ordering::Release);
    }

    #[getter]
    fn is_closed(&self) -> bool {
        self.closed.load(Ordering::Acquire)
    }

    fn __len__(&self) -> PyResult<usize> {
        Ok(self
            .items
            .lock()
            .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?
            .len())
    }

    #[getter]
    fn remaining_capacity(&self) -> PyResult<usize> {
        let len = self
            .items
            .lock()
            .map_err(|_| PyRuntimeError::new_err("native update queue lock was poisoned"))?
            .len();
        Ok(self.capacity.saturating_sub(len))
    }
}

#[pyclass]
struct NativeRegexFilter {
    compiled: regex::Regex,
}

#[pymethods]
impl NativeRegexFilter {
    #[new]
    #[pyo3(signature = (pattern, flags = 0))]
    fn new(pattern: &str, flags: u32) -> PyResult<Self> {
        // Python re flag values: IGNORECASE=2, MULTILINE=8, DOTALL=16,
        // UNICODE=32 (already the Rust regex default), VERBOSE=64.
        // ASCII/LOCALE and unknown flags are rejected rather than silently changed.
        let supported = 2 | 8 | 16 | 32 | 64;
        if flags & !supported != 0 {
            return Err(PyValueError::new_err(
                "native regex supports IGNORECASE, MULTILINE, DOTALL, UNICODE and VERBOSE flags",
            ));
        }
        let mut builder = regex::RegexBuilder::new(pattern);
        builder
            .case_insensitive(flags & 2 != 0)
            .multi_line(flags & 8 != 0)
            .dot_matches_new_line(flags & 16 != 0)
            .ignore_whitespace(flags & 64 != 0);
        let compiled = builder.build().map_err(|error| {
            PyValueError::new_err(format!("invalid native regex pattern: {error}"))
        })?;
        Ok(Self { compiled })
    }

    fn __call__(&self, message: &Bound<'_, PyAny>) -> bool {
        let text = message_string_field(message, "text").unwrap_or_default();
        self.compiled.is_match(&text)
    }
}

fn message_string_field(message: &Bound<'_, PyAny>, name: &str) -> Option<String> {
    message
        .getattr(name)
        .ok()
        .and_then(|value| value.extract::<String>().ok())
}

fn message_bool_field(message: &Bound<'_, PyAny>, name: &str) -> bool {
    message
        .getattr(name)
        .ok()
        .and_then(|value| value.extract::<bool>().ok())
        .unwrap_or(false)
}

/// Evaluate one built-in message predicate without crossing back into Python logic.
#[pyfunction]
#[pyo3(signature = (message, kind, values, case_sensitive = false))]
fn evaluate_message_filter(
    message: &Bound<'_, PyAny>,
    kind: &str,
    values: Vec<String>,
    case_sensitive: bool,
) -> PyResult<bool> {
    let text = message_string_field(message, "text").unwrap_or_default();
    let sender_id = message_string_field(message, "sender_id").unwrap_or_default();
    let chat_id = message_string_field(message, "chat_id").unwrap_or_default();
    let chat_type = message_string_field(message, "chat_type").unwrap_or_default();
    let matches_any = |candidate: &str, choices: &[String], insensitive: bool| {
        if choices.is_empty() {
            return false;
        }
        choices.iter().any(|choice| {
            if insensitive {
                candidate.to_lowercase() == choice.to_lowercase()
            } else {
                candidate == choice
            }
        })
    };

    let result = match kind {
        "is_text" => !text.is_empty(),
        "is_command" => text.trim_start().starts_with('/'),
        "command" => {
            let command = text
                .trim()
                .strip_prefix('/')
                .and_then(|value| value.split_whitespace().next())
                .map(|value| value.split('@').next().unwrap_or(value));
            match command {
                Some(_) if values.is_empty() => true,
                Some(command) => values
                    .iter()
                    .any(|value| value.trim_start_matches('/') == command),
                None => false,
            }
        }
        "contains" => {
            let haystack = if case_sensitive {
                text.clone()
            } else {
                text.to_lowercase()
            };
            values.first().is_some_and(|needle| {
                let needle = if case_sensitive {
                    needle.clone()
                } else {
                    needle.to_lowercase()
                };
                haystack.contains(&needle)
            })
        }
        "sender" => matches_any(&sender_id, &values, false),
        "chat" => matches_any(&chat_id, &values, false),
        "chat_type" => matches_any(&chat_type, &values, true),
        "private" => message_bool_field(message, "is_private"),
        "group" => message_bool_field(message, "is_group"),
        "channel" => message_bool_field(message, "is_channel"),
        "has_file" => message_bool_field(message, "has_file"),
        "is_media" => message_bool_field(message, "is_media"),
        "is_sticker" => message_bool_field(message, "is_sticker"),
        "is_poll" => message_bool_field(message, "is_poll"),
        "is_contact" => message_bool_field(message, "is_contact"),
        "is_location" => message_bool_field(message, "is_location"),
        "is_reply" => message_bool_field(message, "is_reply"),
        "is_forwarded" => message_bool_field(message, "is_forwarded"),
        _ => {
            return Err(PyValueError::new_err(format!(
                "unsupported native message filter '{kind}'"
            )))
        }
    };
    Ok(result)
}

/// Select matching handler registrations using native update/command metadata.
#[pyfunction]
fn match_handler_indices(
    update: &Bound<'_, PyDict>,
    handlers: &Bound<'_, PyList>,
) -> PyResult<Vec<usize>> {
    let update_value: Value = pythonize::depythonize(update)
        .map_err(|err| PyValueError::new_err(format!("update must be JSON-compatible: {err}")))?;
    let registrations: Vec<Value> = pythonize::depythonize(handlers).map_err(|err| {
        PyValueError::new_err(format!("handler metadata must be JSON-compatible: {err}"))
    })?;
    let update_type = update_value
        .get("type")
        .and_then(Value::as_str)
        .filter(|value| !value.is_empty())
        .ok_or_else(|| PyValueError::new_err("update requires a non-empty string 'type'"))?;
    let inline = update_value.get("inline_message").unwrap_or(&Value::Null);
    let message = update_value
        .get("new_message")
        .or_else(|| update_value.get("updated_message"))
        .unwrap_or(&update_value);
    let text = message.get("text").and_then(Value::as_str).unwrap_or("");
    let command = text
        .trim_start()
        .strip_prefix('/')
        .and_then(|value| value.split_whitespace().next())
        .map(|value| value.split('@').next().unwrap_or(value));

    // InlineMessage exposes aux_data.button_id as the canonical public value.
    // Match against the same field so routing cannot disagree with the handler context.
    let button_id = inline
        .get("aux_data")
        .and_then(|value| value.get("button_id"))
        .and_then(Value::as_str);

    let mut matched = Vec::new();
    for (index, registration) in registrations.iter().enumerate() {
        if !registration.is_object() {
            return Err(PyValueError::new_err(format!(
                "handler registration {index} must be a JSON object"
            )));
        }
        let kind = registration
            .get("kind")
            .and_then(Value::as_str)
            .ok_or_else(|| {
                PyValueError::new_err(format!(
                    "handler registration {index} requires a string 'kind'"
                ))
            })?;
        if !matches!(
            kind,
            "message" | "edited_message" | "callback" | "inline_query" | "event"
        ) {
            return Err(PyValueError::new_err(format!(
                "handler registration {index} has unsupported kind '{kind}'"
            )));
        }

        for field in ["commands", "event_types"] {
            match registration.get(field) {
                None | Some(Value::Null) => {}
                Some(Value::Array(values)) if values.iter().all(Value::is_string) => {}
                Some(_) => {
                    return Err(PyValueError::new_err(format!(
                        "handler registration {index} field '{field}' must be an array of strings or null"
                    )));
                }
            }
        }
        match registration.get("button_id") {
            None | Some(Value::Null) | Some(Value::String(_)) => {}
            Some(_) => {
                return Err(PyValueError::new_err(format!(
                    "handler registration {index} field 'button_id' must be a string or null"
                )));
            }
        }

        let kind_matches = match kind {
            "message" => update_type == "NewMessage",
            "edited_message" => update_type == "UpdatedMessage",
            "callback" | "inline_query" => update_type == "ReceiveQuery",
            "event" => !matches!(
                update_type,
                "NewMessage" | "UpdatedMessage" | "ReceiveQuery"
            ),
            _ => unreachable!("kind was validated above"),
        };
        if !kind_matches {
            continue;
        }

        if let Some(commands) = registration.get("commands").and_then(Value::as_array) {
            if !commands.iter().any(|item| item.as_str() == command) {
                continue;
            }
        }
        if let Some(expected_button) = registration.get("button_id").and_then(Value::as_str) {
            if Some(expected_button) != button_id {
                continue;
            }
        }
        if let Some(event_types) = registration.get("event_types").and_then(Value::as_array) {
            let nested_event_type = update_value
                .get("event_data")
                .and_then(|event| event.get("type"))
                .and_then(Value::as_str);
            if !event_types.iter().any(|item| {
                let Some(expected) = item.as_str() else {
                    return false;
                };
                expected == update_type
                    || (update_type == "EventData" && Some(expected) == nested_event_type)
            }) {
                continue;
            }
        }
        matched.push(index);
    }
    Ok(matched)
}
/// Reusable native handler-registration table for router dispatch.
#[pyclass]
struct NativeHandlerTable {
    registrations: Py<PyList>,
}

#[pymethods]
impl NativeHandlerTable {
    #[new]
    fn new(py: Python<'_>, handlers: &Bound<'_, PyList>) -> PyResult<Self> {
        // Validate metadata once at registration-table construction time.
        let probe = PyDict::new(py);
        probe.set_item("type", "NewMessage")?;
        let snapshot: Vec<Value> = pythonize::depythonize(handlers).map_err(|err| {
            PyValueError::new_err(format!("handler metadata must be JSON-compatible: {err}"))
        })?;
        match_handler_indices(&probe, handlers)?;
        let copied = PyList::empty(py);
        for registration in &snapshot {
            copied.append(pythonize::pythonize(py, registration).map_err(|err| {
                PyRuntimeError::new_err(format!(
                    "Could not snapshot native handler metadata: {err}"
                ))
            })?)?;
        }
        Ok(Self {
            registrations: copied.unbind(),
        })
    }

    /// Match an update against the validated registration table.
    fn match_indices(&self, py: Python<'_>, update: &Bound<'_, PyDict>) -> PyResult<Vec<usize>> {
        match_handler_indices(update, &self.registrations.bind(py))
    }

    fn __len__(&self, py: Python<'_>) -> usize {
        self.registrations.bind(py).len()
    }
}

/// Parse and validate the official getUpdates response envelope natively.
#[pyfunction]
fn parse_poll_response<'py>(
    py: Python<'py>,
    response: &Bound<'py, PyAny>,
) -> PyResult<(Bound<'py, PyList>, Option<String>)> {
    let value: Value = pythonize::depythonize(response).map_err(|err| {
        PyValueError::new_err(format!(
            "getUpdates response must be JSON-compatible: {err}"
        ))
    })?;
    let root = value
        .as_object()
        .ok_or_else(|| PyValueError::new_err("getUpdates response must be a JSON object"))?;
    let data = root.get("data").unwrap_or(&value);
    let payload = data
        .as_object()
        .ok_or_else(|| PyValueError::new_err("getUpdates response data must be a JSON object"))?;
    let empty_updates = Value::Array(Vec::new());
    let updates_value = payload.get("updates").unwrap_or(&empty_updates);
    let updates = updates_value
        .as_array()
        .ok_or_else(|| PyValueError::new_err("getUpdates returned a non-list 'updates' field"))?;
    if updates.iter().any(|update| !update.is_object()) {
        return Err(PyValueError::new_err(
            "getUpdates returned an update that is not an object",
        ));
    }
    if updates.iter().any(|update| {
        update
            .get("type")
            .and_then(Value::as_str)
            .is_none_or(|update_type| update_type.trim().is_empty())
    }) {
        return Err(PyValueError::new_err(
            "getUpdates returned an update without a non-empty type",
        ));
    }
    let next_offset = match payload.get("next_offset_id") {
        None | Some(Value::Null) => None,
        Some(Value::String(value)) => Some(value.clone()),
        Some(_) => {
            return Err(PyValueError::new_err(
                "getUpdates next_offset_id must be a string or null",
            ));
        }
    };
    let py_updates = PyList::empty(py);
    for update in updates {
        py_updates.append(pythonize::pythonize(py, update).map_err(|err| {
            PyRuntimeError::new_err(format!("Could not decode native polling update: {err}"))
        })?)?;
    }
    Ok((py_updates, next_offset))
}

/// Native polling scheduler: owns retry policy and idle-poll pacing decisions.
#[pyclass]
struct NativePollScheduler {
    retry: NativeRetryPolicy,
    poll_interval: f64,
}

#[pymethods]
impl NativePollScheduler {
    #[new]
    #[pyo3(signature = (poll_interval = 1.0, retry_initial_delay = 0.5, retry_max_delay = 30.0))]
    fn new(poll_interval: f64, retry_initial_delay: f64, retry_max_delay: f64) -> PyResult<Self> {
        if !poll_interval.is_finite() || poll_interval <= 0.0 {
            return Err(PyValueError::new_err(
                "poll_interval must be finite and greater than zero",
            ));
        }
        Ok(Self {
            retry: NativeRetryPolicy::new(retry_initial_delay, retry_max_delay)?,
            poll_interval,
        })
    }

    /// Return retry delay for a retryable failure, or None for a permanent failure.
    fn on_failure(&mut self, transport_error: bool, status_code: Option<u16>) -> Option<f64> {
        if self.retry.should_retry(transport_error, status_code) {
            Some(self.retry.next_delay())
        } else {
            None
        }
    }

    /// Reset retry state after success and return idle delay only for empty batches.
    fn on_success(&mut self, update_count: usize) -> Option<f64> {
        self.retry.reset();
        if update_count == 0 {
            Some(self.poll_interval)
        } else {
            None
        }
    }

    #[getter]
    fn current_retry_delay(&self) -> f64 {
        self.retry.current_delay()
    }
}

/// Native owner for the active Rubika polling offset.
#[pyclass]
struct NativePollingOffset {
    offset_id: Option<String>,
}

#[pymethods]
impl NativePollingOffset {
    #[new]
    fn new() -> Self {
        Self { offset_id: None }
    }

    fn get(&self) -> Option<String> {
        self.offset_id.clone()
    }

    fn set(&mut self, offset_id: Option<String>) {
        self.offset_id = offset_id;
    }

    fn advance(&mut self, offset_id: String) {
        self.offset_id = Some(offset_id);
    }
}

/// Native bounded exponential-backoff policy for safe polling retries.
#[pyclass]
struct NativeRetryPolicy {
    initial_delay: f64,
    max_delay: f64,
    current_delay: f64,
}

#[pymethods]
impl NativeRetryPolicy {
    #[new]
    fn new(initial_delay: f64, max_delay: f64) -> PyResult<Self> {
        if !initial_delay.is_finite() || initial_delay <= 0.0 {
            return Err(PyValueError::new_err(
                "initial_delay must be finite and greater than zero",
            ));
        }
        if !max_delay.is_finite() || max_delay < initial_delay {
            return Err(PyValueError::new_err(
                "max_delay must be finite and at least initial_delay",
            ));
        }
        Ok(Self {
            initial_delay,
            max_delay,
            current_delay: initial_delay,
        })
    }

    /// Return the current delay, then advance the exponential backoff state.
    fn next_delay(&mut self) -> f64 {
        let delay = self.current_delay;
        self.current_delay = (self.current_delay * 2.0).min(self.max_delay);
        delay
    }

    /// Reset backoff after a successful poll response.
    fn reset(&mut self) {
        self.current_delay = self.initial_delay;
    }

    /// Decide whether a failed read-only polling request is safe to retry.
    fn should_retry(&self, transport_error: bool, status_code: Option<u16>) -> bool {
        transport_error
            || status_code.is_some_and(|status| {
                status == 408 || status == 425 || status == 429 || status >= 500
            })
    }

    #[getter]
    fn current_delay(&self) -> f64 {
        self.current_delay
    }
}

/// Native stable ordering table for before/after/error middleware phases.
/// Indices are sorted once at construction, not on every dispatch.
#[pyclass]
struct NativeMiddlewareTable {
    entries: Vec<(String, u8, u64)>,
    before: Vec<usize>,
    after: Vec<usize>,
    error: Vec<usize>,
}

#[pymethods]
impl NativeMiddlewareTable {
    #[new]
    fn new(registrations: &Bound<'_, PyList>) -> PyResult<Self> {
        let mut entries = Vec::with_capacity(registrations.len());
        let mut before = Vec::new();
        let mut after = Vec::new();
        let mut error = Vec::new();
        for (index, item) in registrations.iter().enumerate() {
            let registration = item.cast::<PyDict>().map_err(|_| {
                PyValueError::new_err(format!("middleware registration {index} must be an object"))
            })?;
            let phase: String = registration
                .get_item("phase")?
                .ok_or_else(|| PyValueError::new_err("middleware registration requires phase"))?
                .extract()?;
            if !matches!(phase.as_str(), "before" | "after" | "error") {
                return Err(PyValueError::new_err(
                    "middleware phase must be before, after, or error",
                ));
            }
            let priority: u8 = registration
                .get_item("priority")?
                .ok_or_else(|| PyValueError::new_err("middleware registration requires priority"))?
                .extract()?;
            if priority > 4 {
                return Err(PyValueError::new_err(
                    "middleware priority must be between 0 and 4",
                ));
            }
            let sequence: u64 = registration
                .get_item("sequence")?
                .ok_or_else(|| PyValueError::new_err("middleware registration requires sequence"))?
                .extract()?;
            if sequence == 0 {
                return Err(PyValueError::new_err(
                    "middleware sequence must be greater than zero",
                ));
            }
            match phase.as_str() {
                "before" => before.push((index, priority, sequence)),
                "after" => after.push((index, priority, sequence)),
                "error" => error.push((index, priority, sequence)),
                _ => unreachable!(),
            }
            entries.push((phase, priority, sequence));
        }
        let sort_indices = |items: &mut Vec<(usize, u8, u64)>| {
            items
                .sort_unstable_by_key(|(index, priority, sequence)| (*priority, *sequence, *index));
        };
        sort_indices(&mut before);
        sort_indices(&mut after);
        sort_indices(&mut error);
        Ok(Self {
            entries,
            before: before.into_iter().map(|item| item.0).collect(),
            after: after.into_iter().map(|item| item.0).collect(),
            error: error.into_iter().map(|item| item.0).collect(),
        })
    }

    /// Return a precomputed phase order; no sorting occurs during dispatch.
    fn ordered_indices(&self, phase: &str) -> PyResult<Vec<usize>> {
        match phase {
            "before" => Ok(self.before.clone()),
            "after" => Ok(self.after.clone()),
            "error" => Ok(self.error.clone()),
            _ => Err(PyValueError::new_err(
                "middleware phase must be before, after, or error",
            )),
        }
    }

    fn __len__(&self) -> usize {
        self.entries.len()
    }
}

#[derive(Clone)]
struct MemoryStateEntry {
    expires_at: Option<Instant>,
    generation: u64,
    value: Value,
}

#[derive(Default)]
struct MemoryState {
    entries: HashMap<(String, String), MemoryStateEntry>,
    expirations: BinaryHeap<Reverse<(Instant, u64, String, String)>>,
    next_generation: u64,
}

#[pyclass]
struct NativeMemoryStateStore {
    capacity: usize,
    state: std::sync::Mutex<MemoryState>,
}

impl NativeMemoryStateStore {
    fn compact_expirations(state: &mut MemoryState) {
        let active = state
            .entries
            .values()
            .filter(|entry| entry.expires_at.is_some())
            .count();
        let threshold = active.saturating_mul(4).saturating_add(64);
        if state.expirations.len() > threshold {
            state.expirations = state
                .entries
                .iter()
                .filter_map(|((namespace, key), entry)| {
                    entry.expires_at.map(|expires_at| {
                        Reverse((expires_at, entry.generation, namespace.clone(), key.clone()))
                    })
                })
                .collect();
        }
    }

    fn purge_expired(state: &mut MemoryState, now: Instant) {
        while let Some(Reverse((expires_at, generation, namespace, key))) =
            state.expirations.peek().cloned()
        {
            if expires_at > now {
                break;
            }
            state.expirations.pop();
            let identity = (namespace, key);
            let is_current = state.entries.get(&identity).is_some_and(|entry| {
                entry.generation == generation && entry.expires_at == Some(expires_at)
            });
            if is_current {
                state.entries.remove(&identity);
            }
        }
        Self::compact_expirations(state);
    }

    fn set_value(
        &self,
        namespace: String,
        key: String,
        value: Value,
        ttl: Option<f64>,
    ) -> PyResult<()> {
        if namespace.is_empty() || key.is_empty() {
            return Err(PyValueError::new_err(
                "state namespace and key must be non-empty strings",
            ));
        }
        let expires_at = match ttl {
            None => None,
            Some(seconds) => {
                if !seconds.is_finite() || seconds <= 0.0 {
                    return Err(PyValueError::new_err(
                        "ttl must be a finite number greater than zero",
                    ));
                }
                let duration = Duration::try_from_secs_f64(seconds)
                    .map_err(|_| PyValueError::new_err("ttl is outside the supported range"))?;
                Some(Instant::now().checked_add(duration).ok_or_else(|| {
                    PyValueError::new_err("ttl exceeds the supported expiration range")
                })?)
            }
        };
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
        Self::purge_expired(&mut state, Instant::now());
        let identity = (namespace.clone(), key.clone());
        if !state.entries.contains_key(&identity) && state.entries.len() >= self.capacity {
            return Err(PyRuntimeError::new_err(format!(
                "Memory state capacity reached ({} entries)",
                self.capacity
            )));
        }
        state.next_generation = state
            .next_generation
            .checked_add(1)
            .ok_or_else(|| PyRuntimeError::new_err("memory state generation counter exhausted"))?;
        let generation = state.next_generation;
        if let Some(expires_at) = expires_at {
            state.expirations.push(Reverse((
                expires_at,
                generation,
                namespace.clone(),
                key.clone(),
            )));
        }
        state.entries.insert(
            identity,
            MemoryStateEntry {
                expires_at,
                generation,
                value,
            },
        );
        Self::compact_expirations(&mut state);
        Ok(())
    }
}

#[pymethods]
impl NativeMemoryStateStore {
    #[new]
    #[pyo3(signature = (capacity = 10000))]
    fn new(capacity: usize) -> PyResult<Self> {
        if capacity == 0 || capacity > 10_000_000 {
            return Err(PyValueError::new_err(
                "capacity must be between 1 and 10,000,000",
            ));
        }
        Ok(Self {
            capacity,
            state: std::sync::Mutex::new(MemoryState::default()),
        })
    }

    fn get(
        &self,
        py: Python<'_>,
        namespace: &str,
        key: &str,
        default: &Bound<'_, PyAny>,
    ) -> PyResult<Py<PyAny>> {
        let value = {
            let mut state = self
                .state
                .lock()
                .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
            Self::purge_expired(&mut state, Instant::now());
            state
                .entries
                .get(&(namespace.to_owned(), key.to_owned()))
                .map(|entry| entry.value.clone())
        };
        match value {
            Some(value) => pythonize::pythonize(py, &value)
                .map(|object| object.unbind())
                .map_err(|err| {
                    PyValueError::new_err(format!("Could not convert stored state value: {err}"))
                }),
            None => Ok(default.clone().unbind()),
        }
    }

    #[pyo3(signature = (namespace, key, value, ttl=None))]
    fn set(
        &self,
        namespace: String,
        key: String,
        value: &Bound<'_, PyAny>,
        ttl: Option<f64>,
    ) -> PyResult<()> {
        let value: Value = pythonize::depythonize(value).map_err(|err| {
            PyValueError::new_err(format!("state value must be JSON serializable: {err}"))
        })?;
        self.set_value(namespace, key, value, ttl)
    }

    #[pyo3(signature = (namespace, key, payload, ttl=None))]
    fn set_json(
        &self,
        namespace: String,
        key: String,
        payload: &str,
        ttl: Option<f64>,
    ) -> PyResult<()> {
        let value: Value = serde_json::from_str(payload).map_err(|err| {
            PyValueError::new_err(format!("state value must be valid JSON: {err}"))
        })?;
        self.set_value(namespace, key, value, ttl)
    }

    fn delete(&self, namespace: &str, key: &str) -> PyResult<bool> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
        let removed = state
            .entries
            .remove(&(namespace.to_owned(), key.to_owned()))
            .is_some();
        Self::compact_expirations(&mut state);
        Ok(removed)
    }

    #[pyo3(signature = (namespace=None))]
    fn clear(&self, namespace: Option<&str>) -> PyResult<usize> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
        let before = state.entries.len();
        match namespace {
            None => state.entries.clear(),
            Some(namespace) => state
                .entries
                .retain(|(entry_namespace, _), _| entry_namespace != namespace),
        }
        let removed = before - state.entries.len();
        Self::compact_expirations(&mut state);
        Ok(removed)
    }

    fn ttl(&self, namespace: &str, key: &str) -> PyResult<Option<f64>> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
        Self::purge_expired(&mut state, Instant::now());
        Ok(state
            .entries
            .get(&(namespace.to_owned(), key.to_owned()))
            .and_then(|entry| entry.expires_at)
            .map(|expires_at| {
                expires_at
                    .saturating_duration_since(Instant::now())
                    .as_secs_f64()
            }))
    }

    fn __len__(&self) -> PyResult<usize> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("memory state store lock is poisoned"))?;
        Self::purge_expired(&mut state, Instant::now());
        Ok(state.entries.len())
    }

    #[getter]
    fn remaining_capacity(&self) -> PyResult<usize> {
        Ok(self.capacity.saturating_sub(self.__len__()?))
    }
}

#[derive(Clone)]
struct ConversationEntry {
    chat_id: String,
    user_id: Option<String>,
    kind: String,
    deadline: Option<Instant>,
}

#[derive(Default)]
struct ConversationState {
    by_id: std::collections::HashMap<u64, ConversationEntry>,
    by_key: std::collections::HashMap<(String, Option<String>, String), Vec<u64>>,
    by_chat: std::collections::HashMap<String, Vec<u64>>,
    deadlines: BinaryHeap<Reverse<(Instant, u64)>>,
}

#[pyclass]
struct NativeConversationRegistry {
    capacity: usize,
    next_id: std::sync::atomic::AtomicU64,
    state: std::sync::Mutex<ConversationState>,
}

impl NativeConversationRegistry {
    fn compact_deadlines(state: &mut ConversationState) {
        let active = state
            .by_id
            .values()
            .filter(|entry| entry.deadline.is_some())
            .count();
        let threshold = active.saturating_mul(4).saturating_add(64);
        if state.deadlines.len() > threshold {
            state.deadlines = state
                .by_id
                .iter()
                .filter_map(|(id, entry)| entry.deadline.map(|deadline| Reverse((deadline, *id))))
                .collect();
        }
    }

    fn deadline_from_seconds(seconds: f64) -> PyResult<Instant> {
        if !seconds.is_finite() || seconds <= 0.0 {
            return Err(PyValueError::new_err(
                "timeout_seconds must be finite and greater than zero",
            ));
        }
        let duration = Duration::try_from_secs_f64(seconds)
            .map_err(|_| PyValueError::new_err("timeout_seconds is outside the supported range"))?;
        Instant::now().checked_add(duration).ok_or_else(|| {
            PyValueError::new_err("timeout_seconds exceeds the supported deadline range")
        })
    }

    fn remove_many_locked(state: &mut ConversationState, waiter_ids: &[u64]) {
        if waiter_ids.is_empty() {
            return;
        }
        let ids: HashSet<u64> = waiter_ids.iter().copied().collect();
        let mut affected_keys = HashSet::new();
        let mut affected_chats = HashSet::new();

        for waiter_id in &ids {
            if let Some(entry) = state.by_id.remove(waiter_id) {
                affected_keys.insert((entry.chat_id.clone(), entry.user_id, entry.kind));
                affected_chats.insert(entry.chat_id);
            }
        }

        for key in affected_keys {
            let remove_key = if let Some(indexed) = state.by_key.get_mut(&key) {
                indexed.retain(|id| !ids.contains(id));
                indexed.is_empty()
            } else {
                false
            };
            if remove_key {
                state.by_key.remove(&key);
            }
        }

        for chat_id in affected_chats {
            let remove_chat = if let Some(indexed) = state.by_chat.get_mut(&chat_id) {
                indexed.retain(|id| !ids.contains(id));
                indexed.is_empty()
            } else {
                false
            };
            if remove_chat {
                state.by_chat.remove(&chat_id);
            }
        }
    }

    fn remove_locked(state: &mut ConversationState, waiter_id: u64) -> bool {
        let Some(entry) = state.by_id.remove(&waiter_id) else {
            return false;
        };
        let key = (
            entry.chat_id.clone(),
            entry.user_id.clone(),
            entry.kind.clone(),
        );
        let remove_key = if let Some(ids) = state.by_key.get_mut(&key) {
            if let Some(position) = ids.iter().position(|id| *id == waiter_id) {
                ids.remove(position);
            }
            ids.is_empty()
        } else {
            false
        };
        if remove_key {
            state.by_key.remove(&key);
        }
        let remove_chat = if let Some(ids) = state.by_chat.get_mut(&entry.chat_id) {
            if let Some(position) = ids.iter().position(|id| *id == waiter_id) {
                ids.remove(position);
            }
            ids.is_empty()
        } else {
            false
        };
        if remove_chat {
            state.by_chat.remove(&entry.chat_id);
        }
        true
    }
}

#[pymethods]
impl NativeConversationRegistry {
    #[new]
    #[pyo3(signature = (capacity = 1024))]
    fn new(capacity: usize) -> PyResult<Self> {
        if capacity == 0 || capacity > 1_000_000 {
            return Err(PyValueError::new_err(
                "capacity must be between 1 and 1,000,000",
            ));
        }
        Ok(Self {
            capacity,
            next_id: std::sync::atomic::AtomicU64::new(1),
            state: std::sync::Mutex::new(ConversationState::default()),
        })
    }

    #[pyo3(signature = (chat_id, user_id, kind, timeout_seconds=None))]
    fn register(
        &self,
        chat_id: String,
        user_id: Option<String>,
        kind: String,
        timeout_seconds: Option<f64>,
    ) -> PyResult<u64> {
        if chat_id.is_empty() {
            return Err(PyValueError::new_err("chat_id must not be empty"));
        }
        if !matches!(kind.as_str(), "message" | "callback") {
            return Err(PyValueError::new_err(
                "conversation kind must be message or callback",
            ));
        }
        let deadline = timeout_seconds
            .map(Self::deadline_from_seconds)
            .transpose()?;
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        if state.by_id.len() >= self.capacity {
            return Err(PyRuntimeError::new_err(format!(
                "Conversation capacity reached ({} pending); complete existing conversations or increase max_pending",
                self.capacity
            )));
        }
        let id = loop {
            let current = self.next_id.load(Ordering::Relaxed);
            let next = current.checked_add(1).ok_or_else(|| {
                PyRuntimeError::new_err("conversation waiter identifier space exhausted")
            })?;
            if self
                .next_id
                .compare_exchange_weak(current, next, Ordering::Relaxed, Ordering::Relaxed)
                .is_ok()
            {
                break current;
            }
        };
        let key = (chat_id.clone(), user_id.clone(), kind.clone());
        state.by_key.entry(key).or_default().push(id);
        state.by_chat.entry(chat_id.clone()).or_default().push(id);
        if let Some(deadline) = deadline {
            state.deadlines.push(Reverse((deadline, id)));
        }
        state.by_id.insert(
            id,
            ConversationEntry {
                chat_id,
                user_id,
                kind,
                deadline,
            },
        );
        Ok(id)
    }

    fn set_deadline(&self, waiter_id: u64, timeout_seconds: Option<f64>) -> PyResult<bool> {
        let deadline = timeout_seconds
            .map(Self::deadline_from_seconds)
            .transpose()?;
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let Some(entry) = state.by_id.get_mut(&waiter_id) else {
            return Ok(false);
        };
        entry.deadline = deadline;
        if let Some(deadline) = deadline {
            state.deadlines.push(Reverse((deadline, waiter_id)));
        }
        Self::compact_deadlines(&mut state);
        Ok(true)
    }

    fn remaining_time(&self, waiter_id: u64) -> PyResult<Option<f64>> {
        let state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let Some(entry) = state.by_id.get(&waiter_id) else {
            return Ok(None);
        };
        Ok(entry.deadline.map(|deadline| {
            deadline
                .saturating_duration_since(Instant::now())
                .as_secs_f64()
        }))
    }

    fn expire_due(&self) -> PyResult<Vec<u64>> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let now = Instant::now();
        let mut expired = Vec::new();
        while let Some(Reverse((deadline, waiter_id))) = state.deadlines.peek().copied() {
            if deadline > now {
                break;
            }
            state.deadlines.pop();
            let is_current_deadline = state
                .by_id
                .get(&waiter_id)
                .is_some_and(|entry| entry.deadline == Some(deadline));
            if is_current_deadline {
                expired.push(waiter_id);
            }
        }
        Self::remove_many_locked(&mut state, &expired);
        Self::compact_deadlines(&mut state);
        Ok(expired)
    }

    fn remove(&self, waiter_id: u64) -> PyResult<bool> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let removed = Self::remove_locked(&mut state, waiter_id);
        Self::compact_deadlines(&mut state);
        Ok(removed)
    }

    fn remove_chat(&self, chat_id: &str, user_id: Option<&str>) -> PyResult<Vec<u64>> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let ids = state.by_chat.get(chat_id).cloned().unwrap_or_default();
        let removed: Vec<u64> = ids
            .into_iter()
            .filter(|id| {
                state.by_id.get(id).is_some_and(|entry| {
                    user_id.map_or(true, |user| entry.user_id.as_deref() == Some(user))
                })
            })
            .collect();
        Self::remove_many_locked(&mut state, &removed);
        Self::compact_deadlines(&mut state);
        Ok(removed)
    }

    fn clear(&self) -> PyResult<Vec<u64>> {
        let mut state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let ids = state.by_id.keys().copied().collect();
        state.by_id.clear();
        state.by_key.clear();
        state.by_chat.clear();
        state.deadlines.clear();
        Ok(ids)
    }

    fn candidates(&self, chat_id: &str, user_id: Option<&str>, kind: &str) -> PyResult<Vec<u64>> {
        let state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        let mut result = Vec::new();
        // Use one monotonic timestamp for the whole lookup. Besides avoiding a
        // clock read for every waiter, this gives the candidate set a coherent
        // expiry boundary when a deadline passes during a large scan.
        let now = Instant::now();
        if let Some(user_id) = user_id {
            if let Some(ids) = state.by_key.get(&(
                chat_id.to_owned(),
                Some(user_id.to_owned()),
                kind.to_owned(),
            )) {
                result.extend(
                    ids.iter()
                        .filter(|id| {
                            state.by_id.get(id).is_some_and(|entry| {
                                entry.deadline.is_none_or(|deadline| deadline > now)
                            })
                        })
                        .copied(),
                );
            }
        }
        if let Some(ids) = state
            .by_key
            .get(&(chat_id.to_owned(), None, kind.to_owned()))
        {
            result.extend(
                ids.iter()
                    .filter(|id| {
                        state.by_id.get(id).is_some_and(|entry| {
                            entry.deadline.is_none_or(|deadline| deadline > now)
                        })
                    })
                    .copied(),
            );
        }
        Ok(result)
    }

    fn __len__(&self) -> PyResult<usize> {
        let state = self
            .state
            .lock()
            .map_err(|_| PyRuntimeError::new_err("conversation registry lock is poisoned"))?;
        Ok(state.by_id.len())
    }

    #[getter]
    fn remaining_capacity(&self) -> PyResult<usize> {
        Ok(self.capacity.saturating_sub(self.__len__()?))
    }
}

#[pyfunction]
fn version() -> &'static str {
    env!("CARGO_PKG_VERSION")
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<NativeClient>()?;
    module.add_class::<NativeUpdateQueue>()?;
    module.add_class::<NativeRegexFilter>()?;
    module.add_class::<NativeRetryPolicy>()?;
    module.add_class::<NativePollingOffset>()?;
    module.add_class::<NativePollScheduler>()?;
    module.add_class::<NativeHandlerTable>()?;
    module.add_class::<NativeMiddlewareTable>()?;
    module.add_class::<NativeConversationRegistry>()?;
    module.add_class::<NativeMemoryStateStore>()?;
    module.add_function(wrap_pyfunction!(parse_poll_response, module)?)?;
    module.add_function(wrap_pyfunction!(match_handler_indices, module)?)?;
    module.add_function(wrap_pyfunction!(evaluate_message_filter, module)?)?;
    module.add_function(wrap_pyfunction!(version, module)?)?;
    Ok(())
}

#[cfg(test)]
mod redirect_policy_tests {
    use super::*;

    fn parse(value: &str) -> Url {
        Url::parse(value).expect("test URL must parse")
    }

    #[test]
    fn polling_retry_policy_uses_capped_exponential_backoff_and_resets() {
        let mut policy = NativeRetryPolicy::new(0.5, 2.0).unwrap();
        assert_eq!(policy.next_delay(), 0.5);
        assert_eq!(policy.next_delay(), 1.0);
        assert_eq!(policy.next_delay(), 2.0);
        assert_eq!(policy.next_delay(), 2.0);
        policy.reset();
        assert_eq!(policy.current_delay(), 0.5);
    }

    #[test]
    fn polling_retry_policy_retries_only_transient_transport_and_http_failures() {
        let policy = NativeRetryPolicy::new(0.5, 8.0).unwrap();
        assert!(policy.should_retry(true, None));
        for status in [408, 425, 429, 500, 502, 503, 599] {
            assert!(policy.should_retry(false, Some(status)), "status {status}");
        }
        for status in [200, 301, 400, 401, 403, 404] {
            assert!(!policy.should_retry(false, Some(status)), "status {status}");
        }
        assert!(!policy.should_retry(false, None));
    }

    #[test]
    fn polling_scheduler_waits_after_empty_batches_and_resets_after_updates() {
        let mut scheduler = NativePollScheduler::new(1.0, 0.5, 4.0).unwrap();
        assert_eq!(scheduler.on_failure(true, None), Some(0.5));
        assert_eq!(scheduler.on_failure(false, Some(503)), Some(1.0));
        assert_eq!(scheduler.on_success(0), Some(1.0));
        assert_eq!(scheduler.current_retry_delay(), 0.5);
        assert_eq!(scheduler.on_success(3), None);
    }

    #[test]
    fn api_retry_allowlist_is_fail_closed_for_side_effecting_methods() {
        for method in [
            "getMe",
            "getChat",
            "getChatMember",
            "getChatMembers",
            "getChatAdmins",
            "getChatMemberCount",
            "getFile",
        ] {
            assert!(
                is_safe_read_method(method),
                "expected read-only method: {method}"
            );
        }

        for method in [
            "sendMessage",
            "sendFile",
            "editMessage",
            "deleteMessage",
            "banChatMember",
            "unbanChatMember",
            "createGroup",
            "setWebhook",
            "getUpdates",
            "",
            "GETME",
        ] {
            assert!(
                !is_safe_read_method(method),
                "method must not be retried automatically: {method}"
            );
        }
    }

    #[test]
    fn upload_mime_inference_handles_common_extensions_and_unknown_files() {
        assert_eq!(infer_content_type(Path::new("photo.JPG")), "image/jpeg");
        assert_eq!(
            infer_content_type(Path::new("archive.tar.gz")),
            "application/gzip"
        );
        assert_eq!(infer_content_type(Path::new("voice.opus")), "audio/opus");
        assert_eq!(infer_content_type(Path::new("clip.mp4")), "video/mp4");
        assert_eq!(
            infer_content_type(Path::new("unknown.custom")),
            "application/octet-stream"
        );
    }

    #[test]
    fn upload_mime_sniffing_prefers_content_signature_over_extension() {
        assert_eq!(
            infer_upload_content_type(Path::new("renamed.jpg"), b"%PDF-1.7"),
            "application/pdf"
        );
        assert_eq!(
            infer_upload_content_type(Path::new("unknown.bin"), b"\x89PNG\r\n\x1a\n"),
            "image/png"
        );
        assert_eq!(
            infer_upload_content_type(Path::new("clip.mp4"), b"not-a-known-signature"),
            "video/mp4"
        );
        assert_eq!(
            infer_upload_content_type(Path::new("plain.bin"), b"not-a-known-signature"),
            "application/octet-stream"
        );
    }

    #[test]
    fn jittered_retry_delay_stays_within_equal_jitter_bounds() {
        let base = Duration::from_secs(8);
        for _ in 0..128 {
            let delay = jittered_retry_delay(base);
            assert!(delay >= Duration::from_secs(4));
            assert!(delay <= base);
        }
        assert_eq!(jittered_retry_delay(Duration::ZERO), Duration::ZERO);
    }

    #[test]
    fn download_client_allows_cross_origin_https_redirects_without_credentials() {
        let previous = [parse("https://rubika.ir/start")];
        assert!(redirect_is_allowed(
            &previous,
            &parse("https://cdn.rubika.ir/file")
        ));
        assert!(!redirect_is_allowed(
            &previous,
            &parse("https://user:pass@cdn.rubika.ir/file")
        ));
    }

    // API and upload clients use Policy::none: unlike downloads, their
    // requests may have side effects and must never be replayed by redirects.

    #[test]
    fn https_redirects_cannot_downgrade_to_http() {
        let previous = [parse("https://rubika.ir/start")];
        assert!(!redirect_is_allowed(
            &previous,
            &parse("http://cdn.rubika.ir/file")
        ));
        assert!(!redirect_is_allowed(
            &previous,
            &parse("http://localhost/file")
        ));
    }

    #[test]
    fn localhost_http_is_limited_to_localhost_test_chains() {
        let previous = [parse("http://127.0.0.1:8080/start")];
        assert!(redirect_is_allowed(
            &previous,
            &parse("http://localhost:8080/next")
        ));
        assert!(!redirect_is_allowed(
            &previous,
            &parse("http://example.com/next")
        ));
    }

    #[test]
    fn temporary_download_guard_only_removes_files_it_created() {
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "webuka-download-guard-{}-{nonce}.part",
            std::process::id()
        ));
        std::fs::write(&path, b"pre-existing").unwrap();

        drop(TemporaryDownloadFile::new(path.clone()));
        assert_eq!(std::fs::read(&path).unwrap(), b"pre-existing");

        let mut collision_guard = TemporaryDownloadFile::new(path.clone());
        assert_eq!(
            collision_guard.create_new().unwrap_err().kind(),
            std::io::ErrorKind::AlreadyExists
        );
        drop(collision_guard);
        assert_eq!(std::fs::read(&path).unwrap(), b"pre-existing");

        std::fs::remove_file(&path).unwrap();
        let mut owned_guard = TemporaryDownloadFile::new(path.clone());
        let file = owned_guard.create_new().unwrap();
        drop(file);
        assert!(path.exists());
        drop(owned_guard);
        assert!(!path.exists());
    }

    #[cfg(unix)]
    #[test]
    fn temporary_download_guard_preserves_preexisting_symlink_on_create_collision() {
        use std::os::unix::fs::symlink;

        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!(
            "webuka-download-guard-symlink-{}-{nonce}",
            std::process::id()
        );
        let path = std::env::temp_dir().join(format!("{stem}.part"));
        let target = std::env::temp_dir().join(format!("{stem}.target"));
        std::fs::write(&target, b"pre-existing-target")
            .expect("symlink target fixture must be created");
        symlink(&target, &path).expect("temporary path symlink fixture must be created");

        let mut guard = TemporaryDownloadFile::new(path.clone());
        let error = guard
            .create_new()
            .expect_err("create_new must reject an occupied symlink path");
        assert_eq!(error.kind(), std::io::ErrorKind::AlreadyExists);

        drop(guard);
        assert!(
            std::fs::symlink_metadata(&path)
                .expect("pre-existing symlink must remain")
                .file_type()
                .is_symlink(),
            "cleanup must not remove a symlink the guard did not create"
        );
        assert_eq!(
            std::fs::read_link(&path).expect("symlink target must remain readable"),
            target
        );
        assert_eq!(
            std::fs::read(&target).expect("original target must remain readable"),
            b"pre-existing-target"
        );

        std::fs::remove_file(&path).expect("symlink fixture must be removed");
        std::fs::remove_file(&target).expect("target fixture must be removed");
    }

    struct FailAfterBytesWriter {
        bytes: Vec<u8>,
        fail_after: usize,
        fail_flush: bool,
    }

    impl tokio::io::AsyncWrite for FailAfterBytesWriter {
        fn poll_write(
            mut self: std::pin::Pin<&mut Self>,
            _cx: &mut std::task::Context<'_>,
            buf: &[u8],
        ) -> std::task::Poll<std::io::Result<usize>> {
            if self.bytes.len() >= self.fail_after {
                return std::task::Poll::Ready(Err(std::io::Error::new(
                    std::io::ErrorKind::WriteZero,
                    "injected disk write failure",
                )));
            }
            let remaining = self.fail_after - self.bytes.len();
            let count = remaining.min(buf.len());
            self.bytes.extend_from_slice(&buf[..count]);
            std::task::Poll::Ready(Ok(count))
        }

        fn poll_flush(
            self: std::pin::Pin<&mut Self>,
            _cx: &mut std::task::Context<'_>,
        ) -> std::task::Poll<std::io::Result<()>> {
            if self.fail_flush {
                std::task::Poll::Ready(Err(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    "injected flush failure",
                )))
            } else {
                std::task::Poll::Ready(Ok(()))
            }
        }

        fn poll_shutdown(
            self: std::pin::Pin<&mut Self>,
            _cx: &mut std::task::Context<'_>,
        ) -> std::task::Poll<std::io::Result<()>> {
            std::task::Poll::Ready(Ok(()))
        }
    }

    #[test]
    fn download_size_check_accepts_exact_limit_and_rejects_overflow() {
        assert_eq!(checked_download_size(0, 0, 0), Some(0));
        assert_eq!(checked_download_size(7, 3, 10), Some(10));
        assert_eq!(checked_download_size(7, 4, 10), None);
        assert_eq!(checked_download_size(usize::MAX, 1, usize::MAX), None);
    }

    #[test]
    fn download_chunk_writer_propagates_partial_disk_write_failure() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let mut writer = FailAfterBytesWriter {
            bytes: Vec::new(),
            fail_after: 3,
            fail_flush: false,
        };

        let error = runtime
            .block_on(write_download_chunk(&mut writer, b"complete-payload"))
            .expect_err("injected write failure must be returned");

        assert_eq!(error.kind(), std::io::ErrorKind::WriteZero);
        assert_eq!(writer.bytes, b"com");
        assert!(error.to_string().contains("injected disk write failure"));
    }

    #[test]
    fn download_flush_failure_is_propagated_and_owned_temp_file_is_cleaned() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "webuka-flush-failure-{}-{nonce}.part",
            std::process::id()
        ));
        let mut guard = TemporaryDownloadFile::new(path.clone());
        let file = guard.create_new().expect("temporary file must be created");
        drop(file);
        assert!(path.exists());

        let mut writer = FailAfterBytesWriter {
            bytes: Vec::new(),
            fail_after: usize::MAX,
            fail_flush: true,
        };
        let error = runtime
            .block_on(flush_download_file(&mut writer))
            .expect_err("injected flush failure must be returned");

        assert_eq!(error.kind(), std::io::ErrorKind::Other);
        assert!(error.to_string().contains("injected flush failure"));
        drop(guard);
        assert!(!path.exists(), "owned temporary file must be removed");
    }

    #[test]
    fn download_sync_failure_is_propagated_and_owned_temp_file_is_cleaned() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let path = std::env::temp_dir().join(format!(
            "webuka-sync-failure-{}-{nonce}.part",
            std::process::id()
        ));
        let mut guard = TemporaryDownloadFile::new(path.clone());
        let file = guard.create_new().expect("temporary file must be created");
        drop(file);
        assert!(path.exists());

        let error = runtime
            .block_on(sync_download_file(async {
                Err(std::io::Error::new(
                    std::io::ErrorKind::Other,
                    "injected sync failure",
                ))
            }))
            .expect_err("injected sync failure must be returned");

        assert_eq!(error.kind(), std::io::ErrorKind::Other);
        assert!(error.to_string().contains("injected sync failure"));
        drop(guard);
        assert!(!path.exists(), "owned temporary file must be removed");
    }

    #[test]
    fn download_publication_success_exposes_complete_file_and_cleans_temp() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-success-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        let payload = b"complete-download-payload";
        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, payload)
            .expect("temporary payload must be written");
        drop(file);

        runtime
            .block_on(publish_download_file(
                temporary.clone(),
                destination.clone(),
                guard,
            ))
            .expect("publication must succeed when destination is absent");

        assert_eq!(
            std::fs::read(&destination).expect("published file must be readable"),
            payload
        );
        assert!(
            !temporary.exists(),
            "temporary path must be removed after successful publication"
        );
        assert_eq!(
            std::fs::read(&destination).expect("published file must remain readable"),
            payload
        );
        std::fs::remove_file(&destination).expect("published fixture must be removed");
    }

    #[test]
    fn concurrent_download_publication_has_exactly_one_winner() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-race-{}-{nonce}", std::process::id());
        let first_temporary = std::env::temp_dir().join(format!("{stem}-first.part"));
        let second_temporary = std::env::temp_dir().join(format!("{stem}-second.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        let first_payload = b"first-complete-download";
        let second_payload = b"second-complete-download";

        let mut first_guard = TemporaryDownloadFile::new(first_temporary.clone());
        let mut first_file = first_guard
            .create_new()
            .expect("first temporary file must be created");
        std::io::Write::write_all(&mut first_file, first_payload)
            .expect("first payload must be written");
        drop(first_file);

        let mut second_guard = TemporaryDownloadFile::new(second_temporary.clone());
        let mut second_file = second_guard
            .create_new()
            .expect("second temporary file must be created");
        std::io::Write::write_all(&mut second_file, second_payload)
            .expect("second payload must be written");
        drop(second_file);

        let (first_result, second_result) = runtime.block_on(async {
            tokio::join!(
                publish_download_file(first_temporary.clone(), destination.clone(), first_guard),
                publish_download_file(second_temporary.clone(), destination.clone(), second_guard)
            )
        });

        assert_ne!(
            first_result.is_ok(),
            second_result.is_ok(),
            "exactly one concurrent publication must win"
        );
        for result in [&first_result, &second_result] {
            if let Err(error) = result {
                assert_eq!(error.kind(), std::io::ErrorKind::AlreadyExists);
            }
        }

        let published = std::fs::read(&destination)
            .expect("the winning publication must create the destination");
        assert!(
            published == first_payload || published == second_payload,
            "destination must contain one complete winner payload"
        );
        // The publication worker owns each guard until its blocking operation
        // completes, including when one publication loses the destination race.
        assert!(!first_temporary.exists());
        assert!(!second_temporary.exists());
        assert_eq!(std::fs::read(&destination).unwrap(), published);
        std::fs::remove_file(&destination).expect("published fixture must be removed");
    }

    #[test]
    fn cancelled_download_publication_keeps_worker_cleanup_ownership() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-cancel-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        let payload = b"complete-after-cancellation";
        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, payload)
            .expect("temporary payload must be written");
        drop(file);

        let (started_tx, started_rx) = tokio::sync::oneshot::channel();
        let (release_tx, release_rx) = tokio::sync::oneshot::channel();
        let (completed_tx, completed_rx) = tokio::sync::oneshot::channel();
        let task = runtime.spawn(publish_download_file_with(
            temporary.clone(),
            destination.clone(),
            guard,
            move |temporary, destination| {
                started_tx.send(()).expect("test must still be waiting");
                release_rx
                    .blocking_recv()
                    .expect("test must release publication");
                publish_download_file_sync(temporary, destination)
            },
            Some(completed_tx),
        ));

        runtime.block_on(async {
            started_rx
                .await
                .expect("blocking publication worker must start");
            task.abort();
            release_tx
                .send(())
                .expect("blocking publication worker must be released");
            completed_rx
                .await
                .expect("worker must drop its guard before reporting completion");
        });

        assert!(
            !temporary.exists(),
            "cancelled caller must not prevent worker-owned temp cleanup"
        );
        assert_eq!(
            std::fs::read(&destination).expect("publication must finish in worker"),
            payload
        );
        std::fs::remove_file(&destination).expect("published fixture must be removed");
    }

    #[test]
    fn publication_worker_panic_drops_owned_temporary_file() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-panic-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, b"must-be-cleaned")
            .expect("temporary payload must be written");
        drop(file);

        let result = runtime.block_on(publish_download_file_with(
            temporary.clone(),
            destination.clone(),
            guard,
            |_, _| -> std::io::Result<()> {
                panic!("injected publication worker panic");
            },
            None,
        ));

        assert!(
            result.is_err(),
            "worker panic must be surfaced as a publication error"
        );
        assert!(
            !temporary.exists(),
            "unwinding the blocking worker must drop its cleanup guard"
        );
        assert!(
            !destination.exists(),
            "a panicking publication worker must not create a destination"
        );
    }

    #[test]
    fn publication_permission_error_preserves_kind_and_cleans_temporary_file() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-permission-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, b"permission-error-payload")
            .expect("temporary payload must be written");
        drop(file);

        let result = runtime.block_on(publish_download_file_with(
            temporary.clone(),
            destination.clone(),
            guard,
            |_, _| {
                Err(std::io::Error::new(
                    std::io::ErrorKind::PermissionDenied,
                    "injected destination permission failure",
                ))
            },
            None,
        ));

        let error = result.expect_err("permission failure must be returned");
        assert_eq!(
            error.kind(),
            std::io::ErrorKind::PermissionDenied,
            "publication must preserve the original filesystem error kind"
        );
        assert_eq!(
            error.to_string(),
            "injected destination permission failure",
            "publication must preserve the underlying filesystem diagnostic"
        );
        assert!(
            !temporary.exists(),
            "failed publication must release the worker-owned temporary file"
        );
        assert!(
            !destination.exists(),
            "permission failure must not leave a destination behind"
        );
    }

    #[test]
    fn download_publication_collision_preserves_destination_and_cleans_temp() {
        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-collision-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.bin"));
        std::fs::write(&destination, b"existing-destination")
            .expect("destination fixture must be created");
        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, b"new-download")
            .expect("temporary payload must be written");
        drop(file);

        let error = runtime
            .block_on(publish_download_file(
                temporary.clone(),
                destination.clone(),
                guard,
            ))
            .expect_err("publication must not replace an existing destination");

        assert_eq!(error.kind(), std::io::ErrorKind::AlreadyExists);
        assert_eq!(
            std::fs::read(&destination).unwrap(),
            b"existing-destination"
        );
        assert!(
            !temporary.exists(),
            "owned temporary file must be cleaned after publication failure"
        );
        assert_eq!(
            std::fs::read(&destination).unwrap(),
            b"existing-destination"
        );
        std::fs::remove_file(&destination).unwrap();
    }

    #[cfg(unix)]
    #[test]
    fn download_publication_symlink_collision_preserves_link_and_target() {
        use std::os::unix::fs::symlink;

        let runtime = tokio::runtime::Builder::new_current_thread()
            .build()
            .expect("Tokio test runtime must build");
        let nonce = SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let stem = format!("webuka-publish-symlink-{}-{nonce}", std::process::id());
        let temporary = std::env::temp_dir().join(format!("{stem}.part"));
        let destination = std::env::temp_dir().join(format!("{stem}.link"));
        let target = std::env::temp_dir().join(format!("{stem}.target"));
        std::fs::write(&target, b"original-target")
            .expect("symlink target fixture must be created");
        symlink(&target, &destination).expect("destination symlink must be created");

        let mut guard = TemporaryDownloadFile::new(temporary.clone());
        let mut file = guard.create_new().expect("temporary file must be created");
        std::io::Write::write_all(&mut file, b"new-download")
            .expect("temporary payload must be written");
        drop(file);

        let error = runtime
            .block_on(publish_download_file(
                temporary.clone(),
                destination.clone(),
                guard,
            ))
            .expect_err("publication must not replace an existing symlink");

        assert_eq!(error.kind(), std::io::ErrorKind::AlreadyExists);
        assert!(
            std::fs::symlink_metadata(&destination)
                .expect("destination entry must remain")
                .file_type()
                .is_symlink(),
            "publication must preserve the destination symlink itself"
        );
        assert_eq!(
            std::fs::read_link(&destination).expect("symlink target must remain readable"),
            target
        );
        assert_eq!(
            std::fs::read(&target).expect("original target must remain readable"),
            b"original-target"
        );
        assert!(
            !temporary.exists(),
            "owned temporary file must be cleaned after symlink collision"
        );

        std::fs::remove_file(&destination).expect("symlink fixture must be removed");
        std::fs::remove_file(&target).expect("target fixture must be removed");
    }
}
