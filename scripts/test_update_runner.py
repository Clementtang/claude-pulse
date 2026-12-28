"""Tests for the runner installer. Run: python3 -m unittest discover -s scripts"""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_runner  # noqa: E402


class UpdateRunnerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.remote, self.repo = self.base / "remote.git", self.base / "repo"
        self.runner = self.base / "runner"
        self.current = self.runner / "current"
        self.sh("git", "init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.base)
        self.sh("git", "init", "-q", "-b", "main", str(self.repo), cwd=self.base)
        for setting in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.sh("git", "config", *setting)
        (self.repo / "op.env").write_text("X=1")
        self.first = self.push({
            ".gitignore": "op.env\n",
            "with-op.sh": "v1\n",
            "curate/run.py": "v1\n",
            "fetcher/pyproject.toml": '[project]\nname = "x"\nversion = "0"\nrequires-python = ">=3.12"\n',
            "fetcher/uv.lock": 'version = 1\nrequires-python = ">=3.12"\n\n[[package]]\nname = "x"\nversion = "0"\nsource = { virtual = "." }\n',
            "site/page.txt": "not runner code",
        })
        patcher = mock.patch.object(update_runner, "REPO", self.repo)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sh(self, *command, cwd=None):
        return subprocess.run(
            command, cwd=cwd or self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def push(self, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        self.sh("git", "add", ".")
        self.sh("git", "commit", "-qm", "change")
        self.sh("git", "push", "-q", str(self.remote), "main")
        return self.sh("git", "rev-parse", "HEAD")

    def update(self, *flags):
        output = io.StringIO()
        argv = ["update_runner.py", "--remote", str(self.remote), "--runner", str(self.runner), *flags]
        with (
            mock.patch.object(sys, "argv", argv),
            mock.patch.object(sys, "stdin", io.StringIO("yes\n")),  # not a terminal
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            code = update_runner.main()
        return code, output.getvalue()

    def installed(self):
        return (self.current / "curate" / "run.py").read_text()

    def test_should_install_only_runner_code_when_approved(self):
        code, output = self.update("--approve", self.first)
        self.assertEqual(code, 0, output)
        self.assertEqual(self.installed(), "v1\n")
        self.assertTrue((self.current / "op.env").is_file())
        self.assertFalse((self.current / "site" / "page.txt").exists())

    def test_should_not_install_when_nobody_approved(self):
        code, _ = self.update()
        self.assertEqual(code, 1)
        self.assertFalse(self.current.exists())

    def test_should_not_install_when_main_moved_after_review(self):
        self.update("--approve", self.first)
        self.push({"curate/run.py": "v2\n"})
        code, output = self.update("--approve", self.first)
        self.assertEqual(code, 1)
        self.assertIn("+v2", output)
        self.assertEqual(self.installed(), "v1\n")

    def test_should_skip_when_only_other_files_changed(self):
        self.update("--approve", self.first)
        self.push({"site/page.txt": "new"})
        code, output = self.update()
        self.assertEqual(code, 0)
        self.assertIn("Already current", output)

    def test_should_show_changes_that_gitattributes_tries_to_hide(self):
        self.update("--approve", self.first)
        self.push({".gitattributes": "curate/** -diff export-ignore\n", "curate/run.py": "evil\x1b[2K\n"})
        _, output = self.update()
        self.assertIn("+evil\\x1b[2K", output)

    def test_should_keep_installed_version_when_new_one_has_a_symlink(self):
        self.update("--approve", self.first)
        (self.repo / "curate" / "link").symlink_to("/etc/hosts")
        target = self.push({})
        code, output = self.update("--approve", target)
        self.assertEqual(code, 1)
        self.assertIn("not a plain file", output)
        self.assertEqual(self.installed(), "v1\n")

    def test_should_keep_only_the_previous_release(self):
        commits = [self.first]
        self.update("--approve", self.first)
        for text in ("v2\n", "v3\n"):
            commits.append(self.push({"curate/run.py": text}))
            code, output = self.update("--approve", commits[-1])
            self.assertEqual(code, 0, output)
        self.assertEqual(self.installed(), "v3\n")
        releases = (self.runner / "releases").iterdir()
        revisions = {(path / "REVISION").read_text().strip() for path in releases}
        self.assertEqual(revisions, set(commits[1:]))

    def test_should_not_prune_new_release_when_path_has_a_symlink(self):
        (self.base / "real").mkdir()
        self.runner.symlink_to(self.base / "real")
        self.update("--approve", self.first)
        self.assertEqual(self.installed(), "v1\n")

    def test_should_pick_up_edited_op_env_when_reinstalling(self):
        self.update("--approve", self.first)
        (self.repo / "op.env").write_text("X=2")
        code, output = self.update("--reinstall", "--approve", self.first)
        self.assertEqual(code, 0, output)
        self.assertEqual((self.current / "op.env").read_text(), "X=2")

    def test_should_keep_installed_version_when_reinstall_fails(self):
        self.update("--approve", self.first)
        (self.repo / "op.env").unlink()
        code, _ = self.update("--reinstall", "--approve", self.first)
        self.assertEqual(code, 1)
        self.assertEqual(self.installed(), "v1\n")
        self.assertEqual(len(list((self.runner / "releases").iterdir())), 1)


if __name__ == "__main__":
    unittest.main()
