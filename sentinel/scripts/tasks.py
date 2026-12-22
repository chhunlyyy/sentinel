"""One task: what the repos looked like when it began, the approvals, and the record of what it changed."""
import hashlib
import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import knowledge

GATES = ("spec", "gherkin", "red")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def git(path, *args):
    result = subprocess.run(["git", "-C", str(path), *args], capture_output=True, text=True)
    return result.stdout if result.returncode == 0 else ""


def repo_paths(workspace, config):
    """{repo id: folder} of the configured repos that are git repos."""
    found = {}
    for repo in config.get("repos") or []:
        path = (Path(workspace) / repo["path"]).resolve()
        if path.is_dir() and git(path, "rev-parse", "--git-dir"):
            found[repo["id"]] = path
    return found


def dirty_files(path):
    """{file: content hash} of what is not committed; a deleted file has the hash None."""
    names = git(path, "diff", "--name-only", "-z", "--relative", "HEAD").split("\0") + git(path, "ls-files", "-o", "-z", "--exclude-standard").split("\0")
    found = {}
    for name in filter(None, names):
        target = path / name
        found[name] = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
    return found


def snapshot(workspace, config):
    return {rid: {"sha": git(path, "rev-parse", "HEAD").strip(), "dirty": dirty_files(path)} for rid, path in repo_paths(workspace, config).items()}


def changes(workspace, config, before):
    """{repo id: {files, commits}} since the snapshot. Files that were already dirty and did not change are left out."""
    result = {}
    for rid, path in repo_paths(workspace, config).items():
        base = before.get(rid) or {}
        files, commits, sha = set(), [], base.get("sha")
        if sha and git(path, "merge-base", sha, "HEAD").strip() == sha:
            commits = git(path, "rev-list", "--reverse", "--first-parent", f"{sha}..HEAD").split()
            files = set(filter(None, git(path, "diff", "--name-only", "-z", "--relative", sha, "HEAD").split("\0")))
        old = base.get("dirty") or {}
        files |= {name for name, digest in dirty_files(path).items() if name not in old or old[name] != digest}
        files = {f for f in files if not f.startswith(".sentinel/") and f != "sentinel.config.yaml"}
        if files or commits:
            result[rid] = {"files": sorted(files), "commits": commits}
    return result


def task_file(state_dir, slug):
    return Path(state_dir) / "tasks" / f"{slug}.json"


def load(state_dir, slug):
    path = task_file(state_dir, slug)
    return json.loads(path.read_text()) if path.exists() else None


def save(state_dir, task):
    path = task_file(state_dir, task["slug"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(task, indent=2) + "\n")


def spec_of(shared_dir, slug):
    return next((p for p in (f"specs/{slug}.md", f"specs/{slug}/spec.md") if (Path(shared_dir) / p).is_file()), None)


def feature_of(shared_dir, slug):
    path = f"specs/{slug}.feature"
    return path if (Path(shared_dir) / path).is_file() else None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest() if Path(path).is_file() else None


def locate(workspace, config, shared_dir, name):
    """The file behind `<repo id>/<path>` or `regression/<file>`; None when it does not exist or leaves its folder."""
    first, _, rest = name.partition("/")
    root = repo_paths(workspace, config).get(first)
    if not root and first == "regression":
        root = (Path(shared_dir) / "regression").resolve()
    path = (root / rest).resolve() if root and rest else None
    return path if path and path.is_file() and root in path.parents else None


def approve(task, gate, by, files=None, command=None, folder=None, skipped=None):
    """Record an approval. New content sends the later gates back, since they were made from the old one."""
    gates = task.setdefault("approvals", {})
    entry = {"by": by, "at": now(), "files": files or {}}
    entry.update({k: v for k, v in (("command", command), ("folder", folder), ("skipped", skipped)) if v})
    if (gates.get(gate) or {}).get("files") != entry["files"]:
        for later in GATES[GATES.index(gate) + 1:]:
            gates.pop(later, None)
    gates[gate] = entry


def open_gates(task):
    """[(gate, why)] that still need an approval; a file changed after its approval opens its gate again."""
    result = []
    for gate in GATES:
        entry = (task.get("approvals") or {}).get(gate)
        if not entry:
            result.append((gate, "not approved yet"))
            continue
        changed = [path for path, sha in entry["files"].items() if digest(path) != sha]
        if changed:
            result.append((gate, "changed after the approval: " + ", ".join(changed)))
    return result


def write_record(workspace, config, shared_dir, task, summary, tests, scrubber):
    """Write the record `run-<slug>` (`verified` by the user, or `auto`) and its index entry. Returns the record's path in the shared repo."""
    shared_dir, slug, key = Path(shared_dir), task["slug"], f"run-{task['slug']}"
    done = changes(workspace, config, task["before"])
    repos = list(done)
    primary = repos[0] if repos else (config.get("repos") or [{"id": "workspace"}])[0]["id"]
    files = sorted(f"{rid}/{name}" for rid, change in done.items() for name in change["files"])
    modules = sorted({f"{rid}/{m}" for rid, change in done.items() for m in knowledge.top_modules(change["files"])})
    date, spec, feature = now(), spec_of(shared_dir, slug), feature_of(shared_dir, slug)
    provenance = "auto" if task.get("auto") else "verified"
    approvals = {gate: "skipped" if entry.get("skipped") else entry["by"] for gate, entry in task["approvals"].items()}
    reached = []
    for rid, change in done.items():
        if change["commits"]:
            branch = git(repo_paths(workspace, config)[rid], "rev-parse", "--abbrev-ref", "HEAD").strip()
            reached.append({"repo": rid, "branch": branch, "sha": change["commits"][-1], "at": date})
    author = git(shared_dir, "config", "user.name").strip()
    index = knowledge.read_index(shared_dir)
    path = (index.get(key) or {}).get("path") or knowledge.record_path(shared_dir, primary, key, date[:7]).relative_to(shared_dir).as_posix()
    meta = {"key": key, "repo": primary, "repos": repos, "provenance": provenance, "status": "active", "date": date, "reached": reached,
            "authors": [author] if author else [], "title": task["task"].strip().split("\n", 1)[0][:200], "files": files, "modules": modules,
            "run": slug, "spec": spec, "feature": feature, "tests": tests, "approvals": approvals}
    body = [f"\n## What was asked\n\n{task['task'].strip()}\n", f"\n## Summary\n\n{summary.strip()}\n"]
    if spec:
        body.append(f"\nSpec: `{spec}`\n")
    if feature:
        body.append(f"\nScenarios: `{feature}`\n")
    if tests:
        body.append("\nRegression tests:\n" + "".join(f"- `regression/{t}`\n" for t in tests))
    knowledge.write_record(shared_dir / path, meta, "".join(body), scrubber=scrubber)
    index[key] = {"path": path, "repo": primary, "repos": repos, "reached": reached, "shas": [c for change in done.values() for c in change["commits"]],
                  "provenance": provenance, "status": "active", "date": date, "files": files}
    knowledge.write_index(shared_dir, index)
    return path
