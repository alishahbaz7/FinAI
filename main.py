"""Run FinAI locally: `python3 main.py` from the repo root.

Needs the backend's dependencies installed first — see README.md for the
one-time virtualenv setup (`backend/.venv`).
"""

from pathlib import Path

import uvicorn

BACKEND_DIR = Path(__file__).resolve().parent / "backend"

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True, app_dir=str(BACKEND_DIR))
