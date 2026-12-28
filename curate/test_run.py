"""Tests for the scheduled runner. Run: python3 -m unittest discover -s curate

The end-to-end tests use a local bare repo and a fake claude, so they need no
network, key or sandbox.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run  # noqa: E402

HEADER = "# Log\n\n| date | time | category | summary | source | url |\n| --- | --- | --- | --- | --- | --- |\n"


def row(n, summary="摘要", date="2026-12-01"):
    return f"| {date} | 08:00 | industry | {summary} | example.com | https://example.com/{n} |\n"


def log(*rows):
    return HEADER + "".join(rows)


def bundle(text, summaries=None):
    files = {name: json.dumps(summaries or {"a": "x"}) for name in run.I18N_FILES}
    return {run.LOG_FILE: text, **files}


class CheckOutputTest(unittest.TestCase):
    def test_should_count_added_and_rewritten_rows(self):
        changes = run.check_log(log(row(1), row(2)), log(row(3), row(1, "新摘要"), row(2)))
        self.assertEqual((changes.added, changes.rewritten, changes.removed), (1, 1, 0))
        self.assertEqual(changes.dates, ("2026-12-01",))

    def test_should_reject_when_history_is_deleted(self):
        with self.assertRaisesRegex(run.PublishError, "removed"):
            run.check_log(log(*(row(i) for i in range(10))), log(row(0)))

    def test_should_reject_when_too_many_rows_are_added(self):
        with self.assertRaisesRegex(run.PublishError, "added"):
            run.check_log(log(row(0)), log(*(row(i) for i in range(60))))

    def test_should_reject_when_text_outside_the_table_changes(self):
        with self.assertRaisesRegex(run.PublishError, "outside"):
            run.check_log(log(row(1)), "extra\n" + log(row(1)))

    def test_should_reject_closing_script_tag_when_json_escaped(self):
        bad = bundle(log(row(1)))
        bad[run.I18N_FILES[0]] = '{"a": "\\u003c/script>"}'
        with self.assertRaisesRegex(run.PublishError, "script"):
            run.check_output(bundle(log(row(1))), bad)

    def test_should_allow_a_mention_of_an_opening_script_tag(self):
        new = bundle(log(row(2, "修復 `<script>` 標籤"), row(1)))
        self.assertEqual(run.check_output(bundle(log(row(1))), new).added, 1)

    def test_should_reject_when_summaries_are_not_strings(self):
        bad = bundle(log(row(1)))
        bad[run.I18N_FILES[0]] = '{"a": ["x"]}'
        with self.assertRaisesRegex(run.PublishError, "strings"):
            run.check_output(bundle(log(row(1))), bad)


class WorkspaceFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        (self.root / "secret").write_text("secret")

    def test_should_refuse_symlinked_file(self):
        (self.root / "log.md").symlink_to(self.root / "secret")
        with self.assertRaisesRegex(run.PublishError, "symlink"):
            run.read_regular_file(self.root, "log.md")

    def test_should_refuse_symlinked_parent(self):
        (self.root / "dir").symlink_to(self.root)
        with self.assertRaisesRegex(run.PublishError, "symlink"):
            run.read_regular_file(self.root, "dir/secret")

    def test_should_refuse_hard_link(self):
        os.link(self.root / "secret", self.root / "log.md")
        with self.assertRaisesRegex(run.PublishError, "plain file"):
            run.read_regular_file(self.root, "log.md")

    def test_should_refuse_fifo_without_hanging(self):
        os.mkfifo(self.root / "log.md")
        with self.assertRaisesRegex(run.PublishError, "plain file"):
            run.read_regular_file(self.root, "log.md")

    def test_should_use_fallback_message_when_subject_is_malformed(self):
        (self.root / "scratch").mkdir()
        changes = run.Changes(2, 0, 0, ("2026-12-01", "2026-12-02"))
        for text in ("rm -rf /", "pulse: " + "x" * 300, ""):
            (self.root / run.MESSAGE_FILE).write_text(text)
            self.assertEqual(
                run.commit_message(self.root, changes), "pulse: add 2 items 2026-12-01..2026-12-02"
            )
        (self.root / run.MESSAGE_FILE).write_text("pulse: add 2 items\nsecond line")
        self.assertEqual(run.commit_message(self.root, changes), "pulse: add 2 items")


class EnvironmentTest(unittest.TestCase):
    def test_should_drop_inherited_credentials(self):
        with mock.patch.dict(os.environ, {"SOME_TOKEN": "x", "ANTHROPIC_API_KEY": "y"}):
            env = run.base_env()
        self.assertNotIn("SOME_TOKEN", env)
        self.assertNotIn("ANTHROPIC_API_KEY", env)


class SandboxSettingsTest(unittest.TestCase):
    def test_should_let_the_ai_read_only_its_workspace_and_temp_folder(self):
        workspace, tmp = Path("/w"), Path("/t")
        files = run.sandbox_settings(workspace, tmp)["sandbox"]["filesystem"]
        self.assertEqual(files["allowRead"], ["/w", "/t"])
        self.assertIn("/Users", files["denyRead"])


FAKE_CLAUDE = """#!/usr/bin/env python3
import json, pathlib, subprocess
BODY
print("tiers=1:1,2:0,3:0,4:0,blocked:0 | searches=11\\nreport")
"""

ADD_ROW = """
log = pathlib.Path("claude_pulse_log.md")
log.write_text(log.read_text().replace("--- |\\n", "--- |\\n| 2026-12-02 | 08:00 | industry | 新 | NAME.com | https://NAME.com/n |\\n", 1))
for path in pathlib.Path("site/src/i18n").glob("summaries-*.json"):
    path.write_text(json.dumps({"2026-12-02|industry|NAME.com": "new", **json.loads(path.read_text())}))
pathlib.Path("data/pending_log_updates.json").write_text("[]")
pathlib.Path("site/scripts/validate-log.mjs").write_text("process.exit(0)")
pathlib.Path("scratch/commit-message.txt").write_text("pulse: add 1 item")
"""


class EndToEndTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.remote, self.repo = self.base / "remote.git", self.base / "repo"
        self.sh("git", "init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.base)
        self.sh("git", "init", "-q", "-b", "main", str(self.repo), cwd=self.base)
        key = "2026-12-01|industry|example.com"
        files = bundle(log(row(1)), {key: "x"})
        # Code on main must never run here, so its validator leaves a trace if it does.
        self.trace = self.base / "main-code-ran"
        files["site/scripts/validate-log.mjs"] = (
            f"import {{writeFileSync}} from 'node:fs'; writeFileSync({json.dumps(str(self.trace))}, '');"
        )
        self.code = self.base / "installed"
        validator = self.code / "site" / "scripts" / "validate-log.mjs"
        validator.parent.mkdir(parents=True)
        validator.write_text(
            "import {readFileSync} from 'node:fs';"
            "const log = readFileSync(process.argv[3] + '/claude_pulse_log.md', 'utf8');"
            "if (process.argv[2] !== '--root' || log.includes('INVALID')) process.exit(1);"
        )
        files[".gitignore"] = "data/\n"
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        for setting in (("user.name", "t"), ("user.email", "t@example.com"), ("commit.gpgsign", "false")):
            self.sh("git", "config", *setting)
        self.sh("git", "add", ".")
        self.sh("git", "commit", "-qm", "seed")
        self.sh("git", "push", "-q", str(self.remote), "main")
        (self.repo / "data").mkdir()
        self.pending = self.repo / run.PENDING_FILE
        self.pending.write_text('[{"guid": "g1"}]')
        for target, value in (
            ("REPO", self.repo), ("CODE", self.code), ("CACHE", self.base / "cache")
        ):
            patcher = mock.patch.object(run, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(run, "notify")
        self.notify = patcher.start()
        self.addCleanup(patcher.stop)

    def sh(self, *command, cwd=None):
        return subprocess.run(
            command, cwd=cwd or self.repo, check=True, capture_output=True, text=True
        ).stdout.strip()

    def run_round(self, body, *flags):
        fake = self.base / "claude"
        fake.write_text(FAKE_CLAUDE.replace("BODY", body))
        fake.chmod(0o755)
        output = io.StringIO()
        argv = ["run.py", "--remote", str(self.remote), "--claude", str(fake), *flags]
        with mock.patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            code = run.main()
        return code, output.getvalue()

    def remote_head(self):
        return self.sh("git", "rev-parse", "main", cwd=self.remote)

    def test_should_push_only_data_files_when_round_adds_a_row(self):
        code, output = self.run_round(ADD_ROW.replace("NAME", "new"))
        self.assertEqual(code, 0, output)
        self.assertRegex(output, r"\+1 items 2026-12-02 — commit \w{7} .*\| tiers=1:1.* \| searches=11")
        changed = self.sh("git", "show", "--name-only", "--format=", "main", cwd=self.remote)
        self.assertEqual(set(changed.split("\n")), set(run.PUBLISHED_FILES))
        self.assertEqual(self.sh("git", "rev-parse", "HEAD"), self.remote_head())
        self.assertEqual(json.loads(self.pending.read_text()), [])

    def test_should_not_run_code_from_main_when_publishing(self):
        code, output = self.run_round(ADD_ROW.replace("NAME", "new"))
        self.assertEqual(code, 0, output)
        self.assertFalse(self.trace.exists())

    def test_should_report_when_installed_runner_is_outdated(self):
        (self.code / "REVISION").write_text(self.remote_head() + "\n")
        _, output = self.run_round("")
        self.assertNotIn("newer than the installed copy", output)
        path = self.repo / "curate" / "run.py"
        path.parent.mkdir()
        path.write_text("changed")
        self.sh("git", "add", "curate")
        self.sh("git", "commit", "-qm", "runner change")
        self.sh("git", "push", "-q", str(self.remote), "main")
        _, output = self.run_round("")
        self.assertIn("newer than the installed copy: curate/run.py", output)

    def test_should_not_push_when_dry_run(self):
        before = self.remote_head()
        code, output = self.run_round(ADD_ROW.replace("NAME", "new"), "--dry-run")
        self.assertEqual(code, 0, output)
        self.assertEqual(self.remote_head(), before)
        self.assertIn("g1", self.pending.read_text())

    def test_should_report_no_news_when_nothing_changed(self):
        before = self.remote_head()
        code, output = self.run_round("")
        self.assertEqual(code, 0)
        self.assertIn("沒有新動態", output)
        self.assertEqual(self.remote_head(), before)

    def test_should_not_publish_when_trusted_validator_fails(self):
        before = self.remote_head()
        code, output = self.run_round(ADD_ROW.replace("NAME", "new").replace("新", "INVALID"))
        self.assertEqual(code, 1)
        self.assertIn("validate-log failed", output)
        self.assertEqual(self.remote_head(), before)
        self.notify.assert_called_once()

    def push_from_elsewhere(self, edit):
        return (
            f"other = {str(self.base / 'other')!r}\n"
            f"subprocess.run(['git', 'clone', '-q', {str(self.remote)!r}, other], check=True)\n"
            f"{edit}\n"
            "subprocess.run(['git', '-C', other, 'add', '.'], check=True)\n"
            "subprocess.run(['git', '-C', other, '-c', 'user.name=o', '-c', 'user.email=o@example.com',"
            " '-c', 'commit.gpgsign=false', 'commit', '-qm', 'other'], check=True)\n"
            "subprocess.run(['git', '-C', other, 'push', '-q', 'origin', 'main'], check=True)\n"
        )

    def test_should_rebase_when_main_moved_without_conflict(self):
        other = self.push_from_elsewhere("pathlib.Path(other, 'README.md').write_text('hi')")
        code, output = self.run_round(other + ADD_ROW.replace("NAME", "new"))
        self.assertEqual(code, 0, output)
        self.assertEqual(self.sh("git", "rev-list", "--count", "main", cwd=self.remote), "3")

    def test_should_skip_round_when_main_moved_with_conflict(self):
        edit = (
            "p = pathlib.Path(other, 'claude_pulse_log.md')\n"
            "p.write_text(p.read_text().replace('--- |\\n', '--- |\\n| 2026-12-02 | 08:00 | industry | 別 | o.com | https://o.com/ |\\n', 1))"
        )
        code, output = self.run_round(self.push_from_elsewhere(edit) + ADD_ROW.replace("NAME", "new"))
        self.assertEqual(code, 1)
        self.assertIn("conflict", output)
        self.assertEqual(self.sh("git", "log", "-1", "--format=%s", "main", cwd=self.remote), "other")
        self.assertEqual(len(self.sh("git", "worktree", "list").split("\n")), 1)


if __name__ == "__main__":
    unittest.main()
