# Managed Python runtimes

The Python runtimes installed locally by `uv` (`UV_PYTHON_INSTALL_DIR`) go here: the project's own Python 3.14 used to
build `.venv/` (via `launchpad/scripts/lib/bootstrap.sh` and `launchpad/scripts/lib/bootstrap.bat`), plus any Python
runtime required by an external app recipe (via `launchpad/scripts/lib/app_install.py`). Everything in this folder
except this `README.md` is git-ignored and stays strictly local to your computer (never uploaded).

Keeping Python here avoids relying on any system-wide Python installation. See
[docs/getting-started.md](../docs/getting-started.md) and
[docs/reference.md](../docs/reference.md#troubleshooting).
