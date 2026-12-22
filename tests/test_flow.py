"""The knowledge flow through the real command, with a bare git repo as the team's shared remote."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

SCRIPTS = Path(__file__).resolve().parents[1] / "sentinel" / "scripts"
sys.path.insert(0, str(SCRIPTS))

import scrub  # noqa: E402

ENV = {**os.environ, "SENTINEL_KB_NO_AGENT": "1", "SENTINEL_KB_NO_SPAWN": "1", "GIT_CONFIG_GLOBAL": os.devnull,
       "GIT_AUTHOR_NAME": "Dev", "GIT_AUTHOR_EMAIL": "dev@example.com", "GIT_COMMITTER_NAME": "Dev", "GIT_COMMITTER_EMAIL": "dev@example.com"}


def git(path, *args):
    return subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True, check=True, env=ENV).stdout.strip()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.remote = self.tmp / "shared.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.remote)], check=True)
        origin = self.tmp / "api.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
        self.a = self.workspace("a", origin, first=True)

    def workspace(self, name, origin, first=False):
        ws = self.tmp / name
        ws.mkdir()
        api = ws / ("api" if first else "my-api-copy")
        git(ws, "clone", "-q", str(origin), str(api))
        if first:
            write(api / "requirements.txt", "fastapi\npytest\n")
            write(api / "tests" / "test_app.py", "def test_ok(): pass\n")
            write(api / "app" / "leave.py", "x = 1\n")
            git(api, "add", "-A")
            git(api, "commit", "-qm", "Add leave balance (#1)")
            git(api, "push", "-q", "origin", "main")
            git(api, "remote", "set-head", "origin", "main")
        return ws

    def run_cli(self, ws, *args, code=0, stdin=""):
        r = subprocess.run([sys.executable, str(SCRIPTS / "sentinel.py"), "--dir", str(ws), *args], capture_output=True, text=True, env=ENV, input=stdin)
        self.assertEqual(r.returncode, code, f"{args}\n{r.stdout}\n{r.stderr}")
        return r.stdout + r.stderr

    def init(self, ws):
        return self.run_cli(ws, "init", "--shared-repo", str(self.remote))

    def index(self, ws):
        return json.loads((ws / ".sentinel" / "shared" / "knowledge" / "index.json").read_text())

    def approve_all(self, ws, slug, *flags):
        """Spec, scenarios and one failing test that the caller's work turns green."""
        specs = ws / ".sentinel" / "shared" / "specs"
        if not (specs / f"{slug}.md").exists():
            write(specs / f"{slug}.md", f"# {slug}\n")
        write(specs / f"{slug}.feature", f"Feature: {slug}\n")
        self.run_cli(ws, "approve", slug, "spec", *flags)
        self.run_cli(ws, "approve", slug, "gherkin", *flags)
        self.run_cli(ws, "approve", slug, "red", "--skip", "no behavior", *flags)

    def finish(self, ws, slug, approve=True, **kw):
        if approve:
            self.approve_all(ws, slug, "--user-confirmed")
        return self.run_cli(ws, "finish", slug, "--user-confirmed", "--summary", "Streams the rows.", **kw)

    def test_init_backfill_start_finish_reaches_a_teammate(self):
        b = self.workspace("b", self.tmp / "api.git")
        git(self.a / "api", "remote", "set-url", "origin", "https://git.host/Team/api.git")
        git(b / "my-api-copy", "remote", "set-url", "origin", "git@git.host:team/api.git")
        self.init(self.a)
        config = yaml.safe_load((self.a / "sentinel.config.yaml").read_text())
        self.assertEqual([(r["id"], r["role"], r["tests"]["unit"]["tool"]) for r in config["repos"]], [("api", "backend", "pytest")])
        self.assertIn("1 change(s) recorded; pushed", self.run_cli(self.a, "kb", "backfill"))

        api, shared = self.a / "api", self.a / ".sentinel" / "shared"
        write(api / "notes.txt", "mine, from before\n")
        out = self.run_cli(self.a, "start", "leave-export", "--task", "Export the leave balance", "--scope", "api/app")
        self.assertIn("pr-1", out)
        self.assertIn("Rules every change must satisfy", out)
        write(api / "app" / "export.py", "y = 1\n")
        write(shared / "specs" / "leave-export.md", "# Leave export\nCSV rows are streamed.\n")
        write(shared / "regression" / "leave-export.py", "def test_export(): pass\n")
        write(shared / "specs" / "someone-elses-draft.md", "draft\n")
        out = self.finish(self.a, "leave-export")
        self.assertIn("pushed", out)
        self.assertIn("someone-elses-draft", out)
        self.assertNotIn("someone-elses-draft", git(self.remote, "ls-tree", "-r", "--name-only", "main"))
        entry = self.index(self.a)["run-leave-export"]
        self.assertEqual(entry["files"], ["api/app/export.py"])
        self.assertEqual(entry["provenance"], "verified")
        self.assertIn("?? app/export.py", git(api, "status", "--porcelain"))

        self.init(b)
        self.assertEqual(yaml.safe_load((b / "sentinel.config.yaml").read_text())["repos"][0]["id"], "api")
        out = self.run_cli(b, "start", "export-pdf", "--task", "Export leave as PDF")
        self.assertIn("Streams the rows.", out)
        self.assertIn("specs/leave-export.md", out)
        self.run_cli(b, "doctor")

    def test_landed_commit_of_a_task_joins_its_record(self):
        self.init(self.a)
        self.run_cli(self.a, "kb", "backfill")
        self.run_cli(self.a, "start", "sick-leave", "--task", "Sick leave")
        api = self.a / "api"
        git(api, "checkout", "-qb", "feature")
        write(api / "app" / "sick.py", "z = 1\n")
        git(api, "add", "-A")
        git(api, "commit", "-qm", "Sick leave")
        self.finish(self.a, "sick-leave")
        git(api, "checkout", "-q", "main")
        git(api, "merge", "-q", "--no-ff", "-m", "Merge pull request #2 from dev/feature", "feature")
        git(api, "push", "-q", "origin", "main")
        self.run_cli(self.a, "kb", "refresh")
        index = self.index(self.a)
        self.assertNotIn("pr-2", index)
        self.assertEqual([r["branch"] for r in index["run-sick-leave"]["reached"]], ["feature", "main"])

    def test_two_people_finish_at_the_same_time(self):
        self.init(self.a)
        b = self.workspace("b", self.tmp / "api.git")
        self.init(b)
        for ws, slug in ((self.a, "one"), (b, "two")):
            self.run_cli(ws, "start", slug, "--task", f"Task {slug}")
            write(ws / ".sentinel" / "shared" / "specs" / f"{slug}.md", f"# {slug}\n")
        self.finish(self.a, "one")
        self.finish(b, "two")
        self.assertLessEqual({"run-one", "run-two"}, set(self.index(b)))
        listed = (b / ".sentinel" / "shared" / "specs" / "index.md").read_text()
        self.assertIn("| one |", listed)
        self.assertIn("| two |", listed)
        self.assertNotIn("<<<<", listed)

    def test_conflict_in_a_written_file_goes_to_the_agent(self):
        self.init(self.a)
        b = self.workspace("b", self.tmp / "api.git")
        self.init(b)
        for ws, text in ((self.a, "from a\n"), (b, "from b\n")):
            self.run_cli(ws, "start", "same", "--task", "Same name")
            write(ws / ".sentinel" / "shared" / "specs" / "same.md", text)
        self.finish(self.a, "same")
        out = self.finish(b, "same", code=4)
        self.assertIn("specs/same.md", out)
        self.assertIn("markers remain", self.run_cli(b, "push", code=4))
        write(b / ".sentinel" / "shared" / "specs" / "same.md", "from a and b\n")
        for path in (b / ".sentinel" / "shared" / "knowledge" / "changes").rglob("run-same.md"):
            path.write_text("".join(l for l in path.read_text().splitlines(True) if not l.startswith(("<<<<", "====", ">>>>"))))
        self.run_cli(b, "push")
        self.assertEqual(git(self.remote, "show", "main:specs/same.md"), "from a and b")

    def test_secret_stops_the_push(self):
        self.init(self.a)
        before = git(self.remote, "rev-parse", "main")
        self.run_cli(self.a, "start", "leak", "--task", "Leak")
        write(self.a / ".sentinel" / "shared" / "specs" / "leak.md", "token: ghp_" + "a1" * 15 + "\n")
        out = self.finish(self.a, "leak", code=1)
        self.assertIn("github token", out)
        self.assertEqual(git(self.remote, "rev-parse", "main"), before)
        write(self.a / ".sentinel" / "shared" / "specs" / "leak.md", "clean\n")
        self.finish(self.a, "leak")

    def test_offline_finish_is_kept_and_pushed_later(self):
        self.init(self.a)
        self.run_cli(self.a, "start", "off", "--task", "Offline")
        self.remote.rename(self.tmp / "gone.git")
        self.finish(self.a, "off", code=1)
        self.run_cli(self.a, "start", "other", "--task", "Still works offline")
        (self.tmp / "gone.git").rename(self.remote)
        self.run_cli(self.a, "push")
        self.assertIn("run-off", git(self.remote, "show", "main:knowledge/index.json"))

    def test_guards(self):
        self.init(self.a)
        self.assertIn("was started here", self.run_cli(self.a, "finish", "x", "--summary", "s", "--user-confirmed", code=1))
        self.assertIn("invalid name", self.run_cli(self.a, "start", "../x", "--task", "t", code=1))
        self.assertIn("exists", self.run_cli(self.a, "init", "--shared-repo", str(self.remote), code=1))
        self.assertIn("password", self.run_cli(self.a, "init", "--force", "--shared-repo", "https://u:tok@host/x.git", code=1))
        self.run_cli(self.a, "start", "done", "--task", "t")
        self.finish(self.a, "done")
        self.assertIn("already has a task", self.run_cli(self.a, "start", "done", "--task", "t", code=1))

    def test_user_approves_each_step_and_edits_open_it_again(self):
        self.init(self.a)
        self.run_cli(self.a, "start", "sick", "--task", "Sick leave")
        shared, api, yes = self.a / ".sentinel" / "shared", self.a / "api", "--user-confirmed"
        red = ("approve", "sick", "red", yes, "--file", "api/tests/sick.sh", "--command", "sh tests/sick.sh")
        self.assertIn("first", self.run_cli(self.a, "approve", "sick", "spec", yes, code=1))
        write(shared / "specs" / "sick.md", "# Sick leave\n")
        self.assertIn("needs the user's yes", self.run_cli(self.a, "approve", "sick", "spec", code=1))
        self.assertIn("next: gherkin", self.run_cli(self.a, "approve", "sick", "spec", yes))
        write(shared / "specs" / "sick.feature", "Feature: sick\n")
        self.assertIn("approve these first: gherkin", self.run_cli(self.a, *red, code=1))
        self.run_cli(self.a, "approve", "sick", "gherkin", yes)

        write(api / "tests" / "sick.sh", "true\n")
        self.assertIn("pass already", self.run_cli(self.a, *red, code=1))
        write(api / "tests" / "sick.sh", "test -f app/sick.py\n")
        self.assertIn("not found", self.run_cli(self.a, "approve", "sick", "red", yes, "--file", "api/../../x", "--command", "false", code=1))
        self.assertIn("next: build", self.run_cli(self.a, *red))
        self.assertIn("do not pass yet", self.finish(self.a, "sick", approve=False, code=1))

        write(api / "app" / "sick.py", "z = 1\n")
        write(api / "tests" / "sick.sh", "true  # weakened\n")
        self.assertIn("red: changed after the approval", self.finish(self.a, "sick", approve=False, code=1))
        self.run_cli(self.a, *red, "--after-change")
        write(shared / "specs" / "sick.md", "# Sick leave, edited\n")
        self.run_cli(self.a, "approve", "sick", "spec", yes)
        out = self.finish(self.a, "sick", approve=False, code=1)
        self.assertIn("gherkin: not approved", out)
        self.assertIn("red: not approved", out)
        self.run_cli(self.a, "approve", "sick", "gherkin", yes)
        self.assertIn("pass already", self.run_cli(self.a, *red, code=1))
        self.run_cli(self.a, *red, "--after-change")
        self.assertIn("needs the user's yes", self.run_cli(self.a, "finish", "sick", "--summary", "s", code=1))
        self.finish(self.a, "sick", approve=False)
        self.assertIn("specs/sick.feature", git(self.remote, "ls-tree", "-r", "--name-only", "main"))

    def test_auto_needs_no_user_and_says_so_in_the_record(self):
        self.init(self.a)
        self.run_cli(self.a, "start", "fast", "--task", "Fast", "--auto")
        self.assertIn("spec: not approved", self.run_cli(self.a, "finish", "fast", "--summary", "s", code=1))
        self.approve_all(self.a, "fast")
        self.run_cli(self.a, "finish", "fast", "--summary", "s")
        entry = self.index(self.a)["run-fast"]
        self.assertEqual(entry["provenance"], "auto")
        self.assertIn("spec: auto", (self.a / ".sentinel" / "shared" / entry["path"]).read_text())

    def test_continuing_an_auto_task_by_hand_asks_the_user_again(self):
        self.init(self.a)
        self.run_cli(self.a, "start", "mix", "--task", "Mix", "--auto")
        self.approve_all(self.a, "mix")
        self.assertIn("still open: spec, gherkin, red", self.run_cli(self.a, "start", "mix", "--task", "Mix"))
        self.assertIn("spec: not approved", self.finish(self.a, "mix", approve=False, code=1))

    def test_init_writes_nothing_while_a_question_is_open(self):
        docs = self.a / "deploy"
        docs.mkdir()
        git(docs, "init", "-q")
        out = self.run_cli(self.a, "init", "--shared-repo", str(self.remote), code=1)
        self.assertIn("What is deploy?", out)
        self.assertFalse((self.a / "sentinel.config.yaml").exists())
        plan = json.loads(self.run_cli(self.a, "scan"))
        self.assertIn("role of", self.run_cli(self.a, "init", "--shared-repo", str(self.remote), "--plan", "-", code=1, stdin=json.dumps(plan)))
        next(r for r in plan["repos"] if r["id"] == "deploy")["role"] = "infra"
        self.run_cli(self.a, "init", "--shared-repo", str(self.remote), "--plan", "-", stdin=json.dumps(plan))
        self.assertEqual(json.loads(self.run_cli(self.a, "scan"))["questions"][0]["repo"], "deploy")  # it has no remote to know it by

    def test_force_keeps_ids_branches_and_backs_up(self):
        write(self.a / "sentinel.config.yaml", yaml.safe_dump({"version": 1, "repos": [
            {"id": "backend", "path": "./api", "role": "backend", "profile": "python", "knowledge": {"branches": ["main"]}, "commands": {"test": "pytest"}}],
            "state": {"dir": ".sentinel", "shared_repo": str(self.remote)}, "routing": {}}))
        self.run_cli(self.a, "init", "--force")
        config = yaml.safe_load((self.a / "sentinel.config.yaml").read_text())
        self.assertEqual((config["repos"][0]["id"], config["repos"][0]["commands"]), ("backend", {"test": "pytest"}))
        self.assertNotIn("routing", config)
        self.assertIn("routing", (self.a / "sentinel.config.yaml.bak").read_text())

    def test_local_only(self):
        self.run_cli(self.a, "init", "--local-only")
        self.run_cli(self.a, "kb", "backfill")
        self.run_cli(self.a, "start", "solo", "--task", "Leave work")
        self.assertIn("local only", self.finish(self.a, "solo"))
        self.assertIn("run-solo", self.run_cli(self.a, "context", "leave work"))

    def test_image_names_are_not_emails(self):
        s = scrub.Scrubber(self.tmp, [])
        self.assertEqual(s.findings("Icon-App-20x20@2x.png AppIcon@3x~ipad.png a@1.5x.webp"), [])
        self.assertEqual(s.findings("someone@company.com"), ["email"])


if __name__ == "__main__":
    unittest.main()
