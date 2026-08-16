"""Run FinAI locally.

    python3 main.py

Works from the repo root with or without the virtualenv activated — if
`backend/.venv` exists and we aren't already running inside it, this
re-executes itself with that interpreter. That way "Run" in an editor
works without first selecting the right interpreter.
"""

import os
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND_DIR = ROOT / "backend"
VENV_DIR = BACKEND_DIR / ".venv"
VENV_PYTHON = VENV_DIR / "bin" / "python3"
HOST = "127.0.0.1"
PORT = 8000


def _running_inside_venv() -> bool:
    """Compare sys.prefix, not sys.executable.

    A venv's bin/python3 is typically a symlink to the base interpreter, so
    resolving executable paths makes the venv and the system Python look
    identical. sys.prefix is what actually differs.
    """
    try:
        return Path(sys.prefix).resolve() == VENV_DIR.resolve()
    except OSError:
        return False


def _reexec_in_venv() -> None:
    """Restart this script under the project virtualenv's interpreter."""
    print(f"Starting FinAI using {VENV_PYTHON}", flush=True)
    result = subprocess.run([str(VENV_PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]])
    sys.exit(result.returncode)


def _setup_instructions() -> str:
    return (
        "\nFinAI's dependencies aren't installed yet. Run this once:\n\n"
        "    cd backend\n"
        "    python3 -m venv .venv\n"
        "    source .venv/bin/activate\n"
        "    pip install -r requirements.txt\n\n"
        "Then start the app again with: python3 main.py\n"
    )


def main() -> None:
    if not _running_inside_venv():
        if VENV_PYTHON.exists():
            _reexec_in_venv()
            return
        # No virtualenv at all — uvicorn almost certainly isn't importable.
        try:
            import uvicorn  # noqa: F401
        except ImportError:
            print(_setup_instructions(), file=sys.stderr)
            sys.exit(1)

    try:
        import uvicorn
    except ImportError:
        print(_setup_instructions(), file=sys.stderr)
        sys.exit(1)

    url = f"http://{HOST}:{PORT}"
    print(f"\nFinAI is starting at {url} — press Ctrl+C to stop.\n", flush=True)

    # Uvicorn's reloader re-runs this module in a child process; only the
    # parent should open a browser tab, or every code edit spawns another.
    if os.environ.get("FINAI_BROWSER_OPENED") != "1":
        os.environ["FINAI_BROWSER_OPENED"] = "1"
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()

    uvicorn.run(
        "app.main:app",
        host=HOST,
        port=PORT,
        reload=True,
        app_dir=str(BACKEND_DIR),
    )


if __name__ == "__main__":
    main()
