"""Entry point for the detached background worker: python -m tdb.worker <job_dir>."""

from __future__ import annotations

import sys
from pathlib import Path

from .jobs import run

if __name__ == "__main__":
    run(Path(sys.argv[1]))
