"""The worker's health signal: a file the scheduler touches every minute.

The container health check runs `python -m app.core.heartbeat`: exit 0 if the file is fresh, 1 if it is
missing or stale. The file lives in the temporary directory (a tmpfs in compose), so a restarted container
has none until the worker has beaten. Imports only the standard library, as it runs inside the health check.
"""

import sys
import tempfile
import time
from pathlib import Path

HEARTBEAT_FILE = Path(tempfile.gettempdir()) / "arthascope-worker-heartbeat"
INTERVAL_SECONDS = 60
MAX_AGE_SECONDS = 3 * INTERVAL_SECONDS  # two missed beats are tolerated


def beat() -> None:
    HEARTBEAT_FILE.touch()


def is_alive(*, now: float | None = None, path: Path = HEARTBEAT_FILE) -> bool:
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except FileNotFoundError:
        return False
    return age <= MAX_AGE_SECONDS


if __name__ == "__main__":
    sys.exit(0 if is_alive() else 1)
