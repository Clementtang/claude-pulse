"""Install the code that the scheduled jobs run, after a person has reviewed it.

The LaunchAgents run a fixed copy under ~/.local/share/claude-pulse, never the
everyday checkout, so a push to main cannot execute anything on this machine by
itself. Run the installed copy of this script to update:

    python3 ~/.local/share/claude-pulse/current/scripts/update_runner.py

It shows what changed since the installed version and asks before switching.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HOME = Path.home()
REPO = Path(os.environ.get("CLAUDE_PULSE_REPO", HOME / "claude-pulse"))
RUNNER = HOME / ".local" / "share" / "claude-pulse"
REMOTE = "https://github.com/Clementtang/claude-pulse.git"
# Everything a scheduled job executes. Code outside this list must not be run by one.
RUNNER_PATHS = (
    "with-op.sh",
    "curate",
    "fetcher",
    "scripts/update_runner.py",
    "site/scripts/validate-log.mjs",
)
REVISION_FILE = "REVISION"


class UpdateError(Exception):
    """The new version was not installed."""


def git(*args: str) -> bytes:
    return subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=REPO, check=True, capture_output=True, timeout=180
    ).stdout


def installed_revision(runner: Path) -> str | None:
    path = runner / "current" / REVISION_FILE
    return path.read_text().strip() if path.is_file() else None


def show_changes(installed: str | None, target: str) -> None:
    if installed is None:
        print(f"First install, from {target}:")
        print(git("ls-tree", "-r", "--name-only", target, "--", *RUNNER_PATHS).decode())
        return
    # --text and the --no-* flags stop a .gitattributes file from hiding a change.
    options = ("--text", "--no-ext-diff", "--no-textconv", "--no-renames")
    diff = git("diff", *options, installed, target, "--", *RUNNER_PATHS).decode(errors="replace")
    # Escape control characters so a diff cannot rewrite what the terminal shows.
    print("".join(c if c.isprintable() or c in "\n\t" else repr(c)[1:-1] for c in diff))


def export(target: str, release: Path) -> None:
    """Write the exact committed bytes; git archive would apply .gitattributes."""
    listing = git("ls-tree", "-r", "-z", target, "--", *RUNNER_PATHS).decode()
    for entry in filter(None, listing.split("\0")):
        meta, name = entry.split("\t", 1)
        mode, _, blob = meta.split()
        if mode not in ("100644", "100755"):
            raise UpdateError(f"{name}: not a plain file")
        path = release / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(git("cat-file", "blob", blob))
        path.chmod(0o755 if mode == "100755" else 0o644)


def install(target: str, runner: Path) -> Path:
    releases = runner / "releases"
    releases.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Always a fresh folder: a failed install must not touch the one in use.
    release = Path(tempfile.mkdtemp(prefix=f"{target[:12]}-", dir=releases))
    try:
        export(target, release)
        secrets = REPO / "op.env"
        if not secrets.is_file():
            raise UpdateError(f"{secrets} is missing")
        shutil.copyfile(secrets, release / "op.env")
        (release / "op.env").chmod(0o600)
        # The jobs run with --no-sync, so dependencies only change here.
        subprocess.run(["uv", "sync", "--frozen"], cwd=release / "fetcher", check=True)
        (release / REVISION_FILE).write_text(target + "\n")
    except BaseException:
        shutil.rmtree(release, ignore_errors=True)
        raise
    link = runner / "current.new"
    link.unlink(missing_ok=True)
    link.symlink_to(Path("releases") / release.name)
    link.replace(runner / "current")
    return release


def prune(runner: Path, keep: set[Path]) -> None:
    """Keep the new release and the one it replaced, for going back."""
    for path in (runner / "releases").iterdir():
        if path.resolve() not in keep:
            shutil.rmtree(path)


def approved(target: str, approve: str | None) -> bool:
    if approve is not None:
        return approve == target
    if not sys.stdin.isatty():
        return False
    return input(f"Install {target[:12]}? Type yes: ").strip() == "yes"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--approve", metavar="COMMIT", help="full id of the commit you reviewed")
    parser.add_argument(
        "--reinstall", action="store_true",
        help="install even if no code changed, e.g. after editing op.env",
    )
    parser.add_argument("--remote", default=REMOTE)
    parser.add_argument("--runner", type=Path, default=RUNNER)
    args = parser.parse_args()
    try:
        git("fetch", "--quiet", args.remote, "+refs/heads/main:refs/remotes/origin/main")
        target = git("rev-parse", "refs/remotes/origin/main").decode().strip()
        installed = installed_revision(args.runner)
        changed = installed is None or git(
            "diff", "--name-only", installed, target, "--", *RUNNER_PATHS
        )
        if not changed and not args.reinstall:
            print(f"Already current: no runner code changed since {installed[:12]}.")
            return 0
        show_changes(installed, target)
        if not approved(target, args.approve):
            print(f"Not installed. Reviewed it? Pass --approve {target}")
            return 1
        previous = (args.runner / "current").resolve()
        prune(args.runner, {install(target, args.runner).resolve(), previous})
    except (UpdateError, OSError, subprocess.SubprocessError) as error:
        detail = (getattr(error, "stderr", None) or b"").decode(errors="replace")
        print(f"Not installed: {error} {detail}".strip(), file=sys.stderr)
        return 1
    print(f"Installed {target[:12]}. The next scheduled run uses it.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
