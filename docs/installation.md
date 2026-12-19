# Installing Webuka

## Install from PyPI

Once a Webuka release has been published, install it with:

```bash
python -m pip install --upgrade webuka
```

The distribution name is `webuka`; the import name is also `webuka`.

A compatible prebuilt wheel includes the native Rust extension. Installing that wheel does **not** require the Rust compiler or a local C toolchain.

## Verify the installation

```bash
python -c "import webuka; print(webuka.__version__)"
```

To inspect the package and native extension diagnostics, use the CLI when installed:

```bash
webuka --version
webuka doctor
```

## Build from source

If no compatible wheel exists for the current Python/platform combination, pip may need to build the extension from source. Source builds require a supported Rust stable toolchain and the platform's native build prerequisites.

For a local development checkout:

```bash
python -m pip install --upgrade maturin
maturin develop --release
python -m pytest -q
```

To build distributable artifacts:

```bash
maturin build --release --out dist
maturin sdist --out dist
```

## Release artifacts

The release workflow builds platform wheels for CPython 3.10–3.13 across its configured Linux, Windows and macOS runners, and builds one source distribution. It validates source-distribution metadata before the release job can publish. PyPI publishing uses GitHub Actions Trusted Publishing; the repository's `pypi` environment must be configured for the project's PyPI Trusted Publisher.

A release is not considered installable from PyPI until its distributions have actually been published. Workflow success alone does not publish on manual dispatch; publishing is gated on a published GitHub Release.
