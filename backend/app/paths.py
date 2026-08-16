"""Where persistent data lives.

A single source of truth so a test or a throwaway server can be pointed at a
scratch directory instead of the real one. This exists because it wasn't
there: a verification run issued a reset against the live app and destroyed
a real paper-trading book. Set FINAI_DATA_DIR to isolate.
"""

import os
from pathlib import Path

DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def data_dir() -> Path:
    """The active data directory, honouring FINAI_DATA_DIR."""
    override = os.environ.get("FINAI_DATA_DIR")
    return Path(override).expanduser() if override else DEFAULT_DATA_DIR
