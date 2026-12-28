"""Where the fetcher keeps its data.

The scheduled jobs run an installed copy of this code (scripts/update_runner.py)
but read and write the everyday checkout, named by CLAUDE_PULSE_REPO.
"""

import os
from pathlib import Path

_CODE_ROOT = Path(__file__).resolve().parents[2]
_repo = os.environ.get("CLAUDE_PULSE_REPO")
if not _repo and (_CODE_ROOT / "REVISION").exists():
    # Without this the fetcher would quietly start over with empty data here.
    raise RuntimeError("installed copy needs CLAUDE_PULSE_REPO")

REPO_ROOT = Path(_repo) if _repo else _CODE_ROOT
DATA_DIR = REPO_ROOT / "data"
