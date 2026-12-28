"""Where the fetcher keeps its data.

The scheduled jobs run an installed copy of this code (scripts/update_runner.py)
but read and write the everyday checkout, named by CLAUDE_PULSE_REPO.
"""

import os
from pathlib import Path

REPO_ROOT = Path(
    os.environ.get("CLAUDE_PULSE_REPO") or Path(__file__).resolve().parents[2]
)
DATA_DIR = REPO_ROOT / "data"
