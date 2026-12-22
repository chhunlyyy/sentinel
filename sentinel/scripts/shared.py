"""The team's shared git repo, cloned to .sentinel/shared: pull, commit chosen paths, merge and push."""
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
URL_START = re.compile(r"^(https?://|ssh://|git://|file://|[A-Za-z0-9._-]+@[A-Za-z0-9.-]+:|/|\./|\.\./|~)")
CONFLICT_EXIT = 4

README = """# Sentinel shared repo

This private repository holds what the team shares. Sentinel clones it to `.sentinel/shared/` in each workspace.

| Path | What it holds |
|---|---|
| `invariants.md` | project rules every change must satisfy |
| `guidelines/` | how the team works: conventions, review and test habits |
| `specs/` | what was agreed for a change, plus `index.md` and `index.json` |
| `regression/` | the regression tests kept for everyone |
| `proposals/` | suggested new rules, waiting for a person to move them to `invariants.md` |
| `knowledge/` | change records and code summaries, written by Sentinel |
| `repos.json` | the id, role and tests of each project repo, so every teammate uses the same ids |

Keep this repository private. Never commit real names, national ids, emails, tokens or passwords.
"""
GITIGNORE = "node_modules/\ntest-results/\nplaywright-report/\nqa-users.json\n"


class SharedError(Exception):
    """A problem with the shared repo, worded for the user."""


class Conflict(SharedError):
    """A merge conflict that needs the agent."""


def looks_like_git_url(url):
    return bool(url) and bool(URL_START.match(url.strip()))


def git(directory, *args, check=True):
    result = subprocess.run(["git", "-C", str(directory), *args], capture_output=True, text=True,
                            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    if check and result.returncode != 0:
        raise SharedError(f"git {' '.join(args[:3])} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result


def read_json(text):
    try:
        data = json.loads(text or "{}")
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class Shared:
    def __init__(self, workspace, config):
        state = (config or {}).get("state") or {}
        self.state_dir = Path(workspace) / state.get("dir", ".sentinel")
        self.dir = self.state_dir / "shared"
        self.url = state.get("shared_repo") or ""
        self.ref = state.get("shared_ref") or "main"
        self.local = state.get("shared_mode") == "local"

    @contextmanager
    def lock(self, wait=0):
        """One writer at a time on this machine; the lock goes away with its process. Yields False when it stays busy."""
        self.state_dir.mkdir(parents=True, exist_ok=True)
        with open(self.state_dir / "shared.lock", "w") as handle:
            deadline, told = time.monotonic() + wait, False
            while True:
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        yield False
                        return
                    if not told:
                        print("waiting for the running knowledge refresh", file=sys.stderr, flush=True)
                        told = True
                    time.sleep(1)
            yield True

    def ready(self):
        return (self.dir / "invariants.md").exists() if self.local else (self.dir / ".git").exists()

    def require(self):
        if not self.ready():
            raise SharedError("the shared repo is not set up here; run /sentinel-init")

    # ---- get
    def pull(self):
        """Clone or fast-forward the shared repo. An empty repo gets the starter files."""
        if self.local:
            self.scaffold()
            return
        if not self.url:
            raise SharedError("state.shared_repo is empty; run /sentinel-init")
        if not self.ready():
            if self.dir.exists() and any(self.dir.iterdir()):
                raise SharedError(f"{self.dir} exists but is not a git clone; move it away first")
            self.dir.parent.mkdir(parents=True, exist_ok=True)
            git(self.dir.parent, "clone", "-q", "--", self.url, str(self.dir))
        if self.merging():
            raise Conflict("a merge is open in the shared repo; resolve it, then run `sentinel push`")
        git(self.dir, "fetch", "-q", "origin")
        if git(self.dir, "rev-parse", "--verify", "HEAD", check=False).returncode != 0 and not self.remote_ref():
            if git(self.dir, "ls-remote", "--heads", "origin").stdout.strip():
                raise SharedError(f"the shared repo has no branch {self.ref}; set state.shared_ref")
            git(self.dir, "checkout", "-q", "-B", self.ref)
            self.scaffold()
            self.commit(["."], "Initialize Sentinel shared repo")
            git(self.dir, "push", "-q", "-u", "origin", self.ref)
            return
        git(self.dir, "checkout", "-q", self.ref)
        if self.remote_ref() and not self.ahead():
            git(self.dir, "merge", "-q", "--ff-only", f"origin/{self.ref}")

    def scaffold(self):
        files = {"README.md": README, "invariants.md": (ROOT / "templates" / "invariants.md").read_text(), ".gitignore": GITIGNORE,
                 "guidelines/README.md": "One markdown file per topic, for example `backend.md` or `review.md`.\n", "specs/index.json": "{}\n"}
        for name, content in files.items():
            target = self.dir / name
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content)
        (self.dir / "regression").mkdir(exist_ok=True)
        if not (self.dir / "specs" / "index.md").exists():
            self.render_specs()

    # ---- state
    def remote_ref(self):
        return git(self.dir, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{self.ref}", check=False).returncode == 0

    def merging(self):
        return not self.local and git(self.dir, "rev-parse", "--verify", "--quiet", "MERGE_HEAD", check=False).returncode == 0

    def ahead(self):
        """Files changed by commits that are not on the remote yet."""
        if self.local or not self.remote_ref():
            return []
        out = git(self.dir, "log", "--format=", "--name-only", "-m", "--first-parent", f"origin/{self.ref}..HEAD").stdout
        return sorted({line for line in out.splitlines() if line})

    def uncommitted(self):
        if self.local or not self.ready():
            return []
        return [line[3:] for line in git(self.dir, "status", "--porcelain").stdout.splitlines()]

    # ---- save
    def commit(self, paths, message):
        """Commit only `paths`. False when they hold no change."""
        if self.local:
            return False
        tracked = git(self.dir, "ls-files", "--", *paths).stdout.strip()
        paths = [p for p in paths if (self.dir / p).exists() or tracked and git(self.dir, "ls-files", "--", p).stdout.strip()]
        if not paths:
            return False
        git(self.dir, "add", "-A", "--", *paths)
        if git(self.dir, "diff", "--cached", "--quiet", "--", *paths, check=False).returncode == 0:
            return False
        git(self.dir, *self.identity(), "commit", "-q", "-m", message, "--", *paths)
        return True

    def identity(self):
        known = git(self.dir, "config", "user.email", check=False).stdout.strip()
        return [] if known else ["-c", "user.name=sentinel", "-c", "user.email=sentinel@localhost"]

    def integrate(self):
        """Merge the remote branch and push. Never forces. Raises Conflict when a person's file needs merging by hand."""
        for _ in range(3):
            git(self.dir, "fetch", "-q", "origin")
            if self.remote_ref():
                merge = git(self.dir, *self.identity(), "merge", "--no-edit", f"origin/{self.ref}", check=False)
                if merge.returncode != 0:
                    if not self.merging():
                        raise SharedError(merge.stderr.strip() or merge.stdout.strip())
                    self.merge_derived()
                    left = self.conflicted()
                    if left:
                        raise Conflict("merge conflict in the shared repo. In each file keep what both sides meant and remove the markers, "
                                       "then run `sentinel push`:\n" + "\n".join(f"  {self.dir / f}" for f in left))
                    git(self.dir, *self.identity(), "commit", "-q", "--no-edit")
            push = git(self.dir, "push", "-q", "origin", f"HEAD:{self.ref}", check=False)
            if push.returncode == 0:
                return
        raise SharedError(f"saved and committed locally, but the push failed: {push.stderr.strip()}. Run `sentinel push` to try again")

    def conflicted(self):
        return [f for f in git(self.dir, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split("\0") if f]

    def merge_derived(self):
        """Resolve conflicts in files Sentinel writes: the indexes keep the entries of both sides, a summary takes the remote's."""
        def side(number, name):
            return git(self.dir, "show", f":{number}:{name}", check=False)

        render = False
        for name in self.conflicted():
            target = self.dir / name
            if name in ("knowledge/index.json", "knowledge/cursor.json", "specs/index.json", "repos.json"):
                ours, theirs = read_json(side(2, name).stdout), read_json(side(3, name).stdout)
                merged = {**ours, **theirs}
                for key in ours.keys() & theirs.keys():
                    merged[key] = self.merge_entry(ours[key], theirs[key])
                target.write_text(json.dumps(merged, indent=2, sort_keys=True) + "\n")
            elif name == "specs/index.md":
                render = True
                continue
            elif name.startswith("knowledge/repos/") or self.inferred(side(2, name).stdout) and self.inferred(side(3, name).stdout or "---\nprovenance: inferred\n---\n"):
                if side(3, name).returncode == 0:
                    target.write_text(side(3, name).stdout)
                else:
                    git(self.dir, "rm", "-q", "--cached", "--", name)
                    target.unlink(missing_ok=True)
                    continue
            else:
                continue
            git(self.dir, "add", "--", name)
        if render and "specs/index.json" not in self.conflicted():
            self.render_specs()
            git(self.dir, "add", "--", "specs/index.md")

    @staticmethod
    def inferred(text):
        return "\nprovenance: inferred\n" in text.split("\n---\n", 1)[0] + "\n"

    @staticmethod
    def merge_entry(ours, theirs):
        """One index entry both sides changed: the later one wins, and lists keep the items of both."""
        def stamp(entry):
            return str(entry.get("updated_at") or entry.get("updated") or entry.get("date") or "")

        if not (isinstance(ours, dict) and isinstance(theirs, dict)):
            return theirs
        older, newer = (theirs, ours) if stamp(ours) > stamp(theirs) else (ours, theirs)
        merged = {**older, **newer}
        for key in merged:
            if isinstance(older.get(key), list) and isinstance(newer.get(key), list):
                merged[key] = older[key] + [item for item in newer[key] if item not in older[key]]
        return merged

    def finish_merge(self):
        """Commit a merge whose conflicts were resolved by hand."""
        marked = []
        for name in self.conflicted():
            path = self.dir / name
            if path.exists() and re.search(r"^(<<<<<<<|>>>>>>>) ", path.read_text(errors="ignore"), re.M):
                marked.append(name)
        if marked:
            raise Conflict("conflict markers remain in: " + ", ".join(marked))
        left = self.conflicted()
        if left:
            git(self.dir, "add", "-A", "--", *left)
        git(self.dir, *self.identity(), "commit", "-q", "--no-edit")

    # ---- specs index
    def set_spec(self, slug, tests):
        path = self.dir / "specs" / "index.json"
        index = read_json(path.read_text()) if path.exists() else {}
        entry = index.setdefault(slug, {})
        entry.update(status="implemented", updated=time.strftime("%Y-%m-%d"), tests=sorted({*entry.get("tests", []), *tests}))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(index, indent=2, sort_keys=True) + "\n")
        self.render_specs()

    def render_specs(self):
        path = self.dir / "specs" / "index.json"
        index = read_json(path.read_text()) if path.exists() else {}
        lines = ["# Spec index", "", "| Slug | Status | Updated | PR | Regression tests |", "|---|---|---|---|---|"]
        lines += [f"| {slug} | {e.get('status', '')} | {e.get('updated', '')} | {e.get('pr', '')} | {', '.join(e.get('tests', []))} |"
                  for slug, e in sorted(index.items())]
        (self.dir / "specs" / "index.md").write_text("\n".join(lines) + "\n")
