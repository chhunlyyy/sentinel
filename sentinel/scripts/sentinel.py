#!/usr/bin/env python3
"""The `sentinel` command: the deterministic half of the /sentinel, /sentinel-auto and /sentinel-init skills."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import context  # noqa: E402
import knowledge  # noqa: E402
import scan  # noqa: E402
import scrub  # noqa: E402
import tasks  # noqa: E402
from shared import CONFLICT_EXIT, Conflict, Shared, SharedError, looks_like_git_url, read_json  # noqa: E402

CONFIG_NAME = "sentinel.config.yaml"
KNOWLEDGE_PATHS = ["knowledge", "repos.json"]
WAIT_SECONDS = 900


def load_config(start):
    current = Path(start).resolve()
    for folder in (current, *current.parents):
        path = folder / CONFIG_NAME
        if path.exists():
            config = yaml.safe_load(path.read_text())
            if not isinstance(config, dict):
                sys.exit(f"{path} is not a valid config")
            return folder, config
    sys.exit(f"{CONFIG_NAME} not found; run /sentinel-init")


def scrubber_of(workspace, config):
    roots = [r["path"] for r in config.get("repos") or []]
    return scrub.Scrubber(workspace, scrub.env_values(workspace, roots))


def kb_on(config):
    return knowledge.kb_config(config)["enabled"]


# ---- set up
def cmd_scan(args):
    workspace = Path(args.dir).resolve()
    shared_dir = workspace / ".sentinel" / "shared"
    known = read_json((shared_dir / "repos.json").read_text()) if (shared_dir / "repos.json").exists() else {}
    print(json.dumps(scan.scan(workspace, known, shared_dir if shared_dir.is_dir() else None), indent=2))


def check_plan(plan, workspace):
    """Problems of a repo plan (a scan the user corrected), worded for the skill."""
    repos = plan.get("repos") if isinstance(plan, dict) else None
    if not isinstance(repos, list) or not repos:
        return ["the plan has no repos"]
    problems, seen = [], set()
    for repo in repos:
        if not isinstance(repo, dict) or not re.fullmatch(r"[a-z0-9][a-z0-9-]*", str(repo.get("id") or "")):
            problems.append(f"every repo needs an id of lowercase letters, digits and dashes: {repo!r}"[:200])
            continue
        rid = repo["id"]
        if rid in seen:
            problems.append(f"{rid}: the id is used twice")
        seen.add(rid)
        path = (workspace / str(repo.get("path") or "")).resolve()
        if not repo.get("path") or not path.is_dir():
            problems.append(f"{rid}: the folder {repo.get('path')} does not exist")
        elif not tasks.git(path, "rev-parse", "--git-dir"):
            problems.append(f"{rid}: {repo['path']} is not a git repo; run `git init` there or leave it out")
        for part in repo.get("parts") or [repo]:
            if part.get("role") not in scan.ROLES:
                problems.append(f"{rid}: role of {part.get('path')} is {part.get('role')!r}; ask the user, then use one of {', '.join(scan.ROLES)}")
    return problems


def clean_repo(repo, old):
    """A plan entry as config. What a person wrote for the same folder in the previous config stays."""
    entry = {"id": (old or repo)["id"], "path": repo["path"], "role": repo.get("role"), "stack": repo.get("stack") or "generic"}
    if repo.get("parts"):
        entry.pop("stack")
        entry["parts"] = [{k: p[k] for k in ("path", "role", "stack", "tests") if p.get(k)} for p in repo["parts"]]
        entry["role"] = scan.shape_of(p["role"] for p in repo["parts"])
    elif repo.get("tests"):
        entry["tests"] = repo["tests"]
    kept = (old or {}).get("knowledge") or repo.get("knowledge")
    if kept:
        entry["knowledge"] = kept
    entry.update({k: old[k] for k in ("commands", "guidelines") if (old or {}).get(k)})
    return entry


def cmd_init(args):
    workspace = Path(args.dir).resolve()
    target = workspace / CONFIG_NAME
    old = {}
    if target.exists():
        if not args.force:
            sys.exit(f"{CONFIG_NAME} exists; pass --force to write it again (the old file is kept as {CONFIG_NAME}.bak)")
        old = yaml.safe_load(target.read_text()) or {}
    old_state = old.get("state") or {}
    url = args.shared_repo or ("" if args.local_only else old_state.get("shared_repo") or "")
    if bool(url) == bool(args.local_only):
        sys.exit("pass --shared-repo <git url> (a private repo your team owns), or --local-only to keep the knowledge on this machine")
    if url and not looks_like_git_url(url):
        sys.exit("--shared-repo must be a git URL (https://..., git@host:..., ssh://...) or a path")
    if re.match(r"(?i)https?://[^/@]+:[^/@]+@", url):
        sys.exit("the URL holds a password or token; it would be written to the config. Use a git credential helper or SSH and pass the plain URL")
    folder = old_state.get("dir") or ".sentinel"
    state = {"dir": folder, "shared_mode": "local"} if args.local_only else \
            {"dir": folder, "shared_mode": "git", "shared_repo": url, "shared_ref": args.branch or old_state.get("shared_ref") or "main"}
    shared = Shared(workspace, {"state": state})
    if url and shared.ready() and tasks.git(shared.dir, "remote", "get-url", "origin").strip() != url:
        sys.exit(f"{shared.dir} is a clone of another repo. Move it away first; it may hold work that was not pushed")
    with shared.lock(WAIT_SECONDS) as free:
        if not free:
            sys.exit("a knowledge refresh is still running; try again later")
        shared.pull()
        known = read_json((shared.dir / "repos.json").read_text()) if (shared.dir / "repos.json").exists() else {}
        found = scan.scan(workspace, known, shared.dir)
        if args.plan:
            plan = json.loads(sys.stdin.read() if args.plan == "-" else Path(args.plan).read_text())
        elif found["questions"]:
            print(json.dumps(found, indent=2))
            sys.exit("no config was written: settle the questions above with the user, correct the repos, and pass the file with --plan")
        else:
            plan = found
        problems = check_plan(plan, workspace)
        if problems:
            sys.exit("the plan cannot be used:\n" + "\n".join(f"- {p}" for p in problems))
        before = {(workspace / r["path"]).resolve(): r for r in old.get("repos") or [] if r.get("path")}
        by_remote = {v.get("remote"): k for k, v in known.items() if v.get("remote")}
        repos = []
        for repo in plan["repos"]:
            path = (workspace / repo["path"]).resolve()
            remote = scan.remote_identity(tasks.git(path, "remote", "get-url", "origin"))
            entry = clean_repo({**repo, "id": by_remote.get(remote, repo["id"])}, before.get(path))
            repos.append(entry)
            known[entry["id"]] = {k: v for k, v in {"remote": remote, "role": entry["role"], "stack": entry.get("stack"),
                                                    "tests": entry.get("tests"), "parts": entry.get("parts")}.items() if v}
        if len({r["id"] for r in repos}) != len(repos):
            sys.exit("two repos have the same id: they may be clones of one remote. Leave one of them out")
        roles = [p["role"] for r in repos for p in r.get("parts") or [r]]
        config = {"version": 2, "shape": scan.shape_of(roles), "repos": repos, "state": state}
        if old.get("knowledge"):
            config["knowledge"] = old["knowledge"]
        if target.exists():
            shutil.copy2(target, workspace / f"{CONFIG_NAME}.bak")
        target.write_text(yaml.safe_dump(config, sort_keys=False, allow_unicode=True))
        (shared.dir / "repos.json").write_text(json.dumps(known, indent=2, sort_keys=True) + "\n")
        knowledge.ensure_layout(shared.dir)
        publish(workspace, config, shared, ["knowledge", "repos.json"], "sentinel: project repos")
    ignore(workspace, f"{folder}/")
    print(f"wrote {target} ({config['shape']}: {', '.join(r['id'] for r in repos)})")
    print("next: `sentinel kb backfill --estimate`, then `sentinel doctor`")


def ignore(workspace, line):
    if not tasks.git(workspace, "rev-parse", "--git-dir"):
        return
    path = workspace / ".gitignore"
    lines = path.read_text().splitlines() if path.exists() else []
    if line not in lines:
        path.write_text("\n".join([*lines, line]) + "\n")


def cmd_doctor(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    problems, notes = [], []
    if not shared.ready():
        problems.append("the shared repo is not set up here; run /sentinel-init")
    elif not shared.local:
        if shared.merging():
            problems.append("a merge is open in the shared repo; resolve it, then run `sentinel push`")
        try:
            tip = tasks.git(shared.dir, "ls-remote", "--heads", "origin", shared.ref)
            if not tip:
                problems.append(f"the shared repo cannot be reached, or it has no branch {shared.ref}")
        except OSError as e:
            problems.append(str(e))
        if shared.ahead():
            notes.append("the shared repo has commits that are not pushed; run `sentinel push`")
        if shared.uncommitted():
            notes.append(f"the shared repo has uncommitted files: {', '.join(shared.uncommitted()[:8])}")
    git_repos = tasks.repo_paths(workspace, config)
    for repo in config.get("repos") or []:
        if repo["id"] not in git_repos:
            problems.append(f"{repo['id']}: {repo['path']} is missing or not a git repo")
        for part in repo.get("parts") or [repo]:
            if part.get("role") in ("frontend", "fullstack", "mobile", "backend") and not part.get("tests") and not repo.get("commands"):
                notes.append(f"{repo['id']}: no tests are configured for {part['role']}")
    if knowledge.kb_config(config)["summarize"] and not shutil.which("claude"):
        notes.append("the `claude` command was not found, so change records get no written summary")
    for note in notes:
        print(f"note: {note}")
    if problems:
        sys.exit("\n".join(f"- {p}" for p in problems))
    print("doctor: ok")


# ---- publish
def publish(workspace, config, shared, paths, message, push=True):
    """Check `paths` for secrets, commit them, push. The caller holds the lock."""
    existing = [shared.dir / p for p in paths if (shared.dir / p).exists()]
    problems = scrub.check_paths(existing, scrubber_of(workspace, config))
    if problems:
        raise SharedError("possible secrets or personal data; nothing was committed or pushed. Fix these files and run the command again:\n"
                          + "\n".join(f"  {path}: {', '.join(found)}" for path, found in sorted(problems.items())))
    if shared.local:
        return "saved in .sentinel/shared (local only)"
    committed = shared.commit(paths, message)
    if not push:
        return "committed, not pushed" if committed else "nothing new"
    if not shared.ahead():
        return "nothing new"
    shared.integrate()
    return "pushed to the shared repo"


def refresh(workspace, config, shared, summarize=True):
    """Record landed commits, refresh the code summaries, and publish them. The caller holds the lock."""
    if not summarize:
        config = {**config, "knowledge": {**(config.get("knowledge") or {}), "summarize": False}}
    scrubber = scrubber_of(workspace, config)
    results = knowledge.ingest(str(shared.dir), str(workspace), config, scrubber=scrubber)
    # Without Claude only a missing overview is written: a plain one must not replace a written summary.
    repos = [r for r in config.get("repos") or [] if summarize or not (shared.dir / "knowledge" / "repos" / r["id"] / "summary.md").exists()]
    knowledge.refresh_summaries(str(shared.dir), str(workspace), {**config, "repos": repos}, scrubber=scrubber)
    count = sum(n for branches in results.values() for n in branches.values())
    waiting = [f for f in shared.ahead() if not f.startswith("knowledge/") and f != "repos.json"]
    push = knowledge.kb_config(config)["auto_push"] and not waiting
    return count, publish(workspace, config, shared, KNOWLEDGE_PATHS, "sentinel: knowledge refresh", push=push)


def spawn_refresh(workspace, shared):
    """Run `sentinel kb refresh` in the background, so a task never waits for summaries."""
    if os.environ.get("SENTINEL_KB_NO_SPAWN"):
        return
    with open(shared.state_dir / "kb-refresh.log", "ab") as log:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--dir", str(workspace), "kb", "refresh"],
                         stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)


# ---- one task
def valid_slug(slug):
    if not tasks.SLUG.fullmatch(slug):
        sys.exit(f"invalid name {slug!r}: use 1 to 64 lowercase letters, digits and dashes")
    return slug


def cmd_start(args):
    workspace, config = load_config(args.dir)
    slug, shared = valid_slug(args.slug), Shared(workspace, config)
    shared.require()
    with shared.lock() as free:
        if free:
            try:
                shared.pull()
            except Conflict:
                raise
            except SharedError as e:
                print(f"note: using the local copy of the shared repo: {e}", file=sys.stderr)
        else:
            print("note: a knowledge refresh is running; using the local copy of the shared repo", file=sys.stderr)
    task = tasks.load(shared.state_dir, slug)
    if task and not task.get("finished"):
        task["auto"] = args.auto
        if not args.auto:  # what a person did not approve is theirs to approve now
            task["approvals"] = {g: e for g, e in (task.get("approvals") or {}).items() if e["by"] == "user"}
        tasks.save(shared.state_dir, task)
        waiting = ", ".join(gate for gate, _ in tasks.open_gates(task)) or "none"
        print(f"note: continuing {slug}, started {task['started']}; approvals still open: {waiting}", file=sys.stderr)
    elif f"run-{slug}" in knowledge.read_index(shared.dir) or tasks.spec_of(shared.dir, slug):
        sys.exit(f"the shared repo already has a task named {slug}; pick another name")
    else:
        task = {"slug": slug, "task": args.task, "auto": args.auto, "started": tasks.now(), "before": tasks.snapshot(workspace, config)}
        tasks.save(shared.state_dir, task)
    print(context.render(shared.dir, config, task["task"], args.scope or []))
    if kb_on(config):
        spawn_refresh(workspace, shared)


def cmd_context(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    shared.require()
    print(context.render(shared.dir, config, args.query, args.scope or [], args.limit))


def run_tests(entry):
    """Run the approved red test command; True when it passes."""
    print(f"running: {entry['command']}", file=sys.stderr, flush=True)
    return subprocess.run(entry["command"], shell=True, cwd=entry["folder"], stdout=sys.stderr).returncode == 0


def confirmed(task, args, what):
    if not task.get("auto") and not args.user_confirmed:
        sys.exit(f"{what} needs the user's yes. Show it to them and ask, then pass --user-confirmed")
    return "auto" if task.get("auto") else "user"


def open_task(shared, slug):
    task = tasks.load(shared.state_dir, slug)
    if not task:
        sys.exit(f"no task named {slug} was started here; run `sentinel start {slug} --task \"...\"` before the work")
    return task


def cmd_approve(args):
    workspace, config = load_config(args.dir)
    slug, gate, shared = valid_slug(args.slug), args.gate, Shared(workspace, config)
    shared.require()
    task = open_task(shared, slug)
    if task.get("finished"):
        sys.exit(f"{slug} is already finished")
    by = confirmed(task, args, f"the {gate} step")
    earlier = [f"{g} ({why})" for g, why in tasks.open_gates(task) if tasks.GATES.index(g) < tasks.GATES.index(gate)]
    if earlier:
        sys.exit("approve these first: " + "; ".join(earlier))
    if args.skip:
        tasks.approve(task, gate, by, skipped=args.skip)
    elif gate == "red":
        if not args.file or not args.command_line:
            sys.exit("the red step needs --file <repo id>/<path> for each test file, and --command with the command that runs them")
        files = {name: tasks.locate(workspace, config, shared.dir, name) for name in args.file}
        missing = [name for name, path in files.items() if not path]
        if missing:
            sys.exit(f"test files not found: {', '.join(missing)}. Write <repo id>/<path>, or regression/<file> for the shared repo")
        folder = (workspace / args.cwd).resolve() if args.cwd else tasks.repo_paths(workspace, config).get(args.file[0].split("/")[0]) or shared.dir
        entry = {"files": {str(path): tasks.digest(path) for path in files.values()}, "command": args.command_line, "folder": str(folder)}
        # once this task had failing tests and the code exists, an edited test need not fail again
        if not (args.after_change and task.get("seen_red")) and run_tests(entry):
            sys.exit("these tests pass already, so they do not show the missing behavior. Fix them, or --skip with the reason")
        task["seen_red"] = True
        tasks.approve(task, gate, by, **entry)
    else:
        name = tasks.spec_of(shared.dir, slug) if gate == "spec" else tasks.feature_of(shared.dir, slug)
        if not name:
            sys.exit(f"write {shared.dir / 'specs' / slug}{'.md' if gate == 'spec' else '.feature'} first")
        tasks.approve(task, gate, by, files={str(shared.dir / name): tasks.digest(shared.dir / name)})
    tasks.save(shared.state_dir, task)
    print(f"{gate}: {'skipped' if args.skip else 'approved'} ({by}); next: {next(iter(tasks.open_gates(task)), ('build it',))[0]}")


def cmd_finish(args):
    workspace, config = load_config(args.dir)
    slug, shared = valid_slug(args.slug), Shared(workspace, config)
    shared.require()
    task = open_task(shared, slug)
    confirmed(task, args, "saving the finished work")
    waiting = tasks.open_gates(task)
    if waiting:
        sys.exit("not finished, these steps need an approval:\n" + "\n".join(f"- {gate}: {why}" for gate, why in waiting))
    summary = sys.stdin.read() if args.summary == "-" else args.summary
    if not summary.strip():
        sys.exit("--summary is empty: say what changed, why, and what to watch out for")
    red = task["approvals"]["red"]
    if red.get("command") and not run_tests(red):
        sys.exit("the approved tests do not pass yet; nothing was saved")
    with shared.lock(WAIT_SECONDS) as free:
        if not free:
            sys.exit("a knowledge refresh is still running; try again later")
        if shared.merging():
            raise Conflict("a merge is open in the shared repo; resolve it, run `sentinel push`, then finish again")
        regression = shared.dir / "regression"
        tests = sorted({*(args.test or []), *(p.name for p in regression.glob(f"{slug}.*") if p.is_file())})
        for name in tests:
            if Path(name).name != name or not (regression / name).is_file():
                sys.exit(f"regression test {name} was not found in {regression}")
        knowledge.ensure_layout(shared.dir)
        record = tasks.write_record(workspace, config, shared.dir, task, summary, tests, scrubber_of(workspace, config))
        paths = ["knowledge", *(f"regression/{t}" for t in tests)]
        if tasks.spec_of(shared.dir, slug):
            shared.set_spec(slug, tests)
            paths += [p for p in (f"specs/{slug}.md", f"specs/{slug}.feature", f"specs/{slug}") if (shared.dir / p).exists()] + ["specs/index.json", "specs/index.md"]
        if (shared.dir / "proposals" / f"{slug}.md").exists():
            paths.append(f"proposals/{slug}.md")
        outcome = publish(workspace, config, shared, paths, f"sentinel: {slug}", push=False)
        tasks.save(shared.state_dir, {**task, "finished": tasks.now()})
        if not shared.local and not args.no_push:
            shared.integrate()
            outcome = "pushed to the shared repo"
        left = shared.uncommitted()
    print(f"{record}: {outcome}")
    if left:
        print(f"note: other uncommitted files in the shared repo were left alone: {', '.join(left[:8])}")


def cmd_push(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    shared.require()
    if shared.local:
        sys.exit("local only: there is no shared remote to push to")
    with shared.lock(WAIT_SECONDS) as free:
        if not free:
            sys.exit("a knowledge refresh is still running; try again later")
        if shared.merging():
            problems = scrub.check_paths([shared.dir / f for f in shared.conflicted() if (shared.dir / f).exists()], scrubber_of(workspace, config))
            if problems:
                sys.exit("possible secrets in: " + ", ".join(sorted(problems)))
            shared.finish_merge()
        shared.integrate()
    print("pushed to the shared repo")


# ---- knowledge
def cmd_kb_refresh(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    if not kb_on(config):
        sys.exit("knowledge is off (knowledge.enabled: false)")
    with shared.lock() as free:
        if not free:
            print("another refresh is running")
            return
        shared.pull()
        if args.repo:
            known = [r for r in config.get("repos") or [] if r["id"] == args.repo]
            if not known:
                sys.exit(f"no repo named {args.repo} in the config")
            config = {**config, "repos": known}
        count, outcome = refresh(workspace, config, shared, summarize=not args.no_summarize)
    print(f"{tasks.now()} {count} change(s) recorded; {outcome}")


def cmd_kb_backfill(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    shared.require()
    if args.months:
        config = {**config, "knowledge": {**(config.get("knowledge") or {}), "backfill_months": args.months}}
    kc = knowledge.kb_config(config)
    cursor = knowledge.read_cursor(shared.dir)
    new = {}
    for rid, branches in knowledge.estimate_backfill(shared.dir, workspace, config).items():
        new[rid] = {b: n for b, n in branches.items() if knowledge.cursor_key(rid, b) not in cursor}
    total = sum(n for branches in new.values() for n in branches.values())
    modules = 0
    for repo in config.get("repos") or []:
        path = (workspace / repo["path"]).resolve()
        tip = knowledge.resolve_branch_tip(path, knowledge.repo_branches(repo, path)[0]) if path.is_dir() else None
        if tip and not (shared.dir / "knowledge" / "repos" / repo["id"] / "summary.md").exists():
            modules += 1 + len(knowledge.find_modules_at_tip(path, tip))
    calls = min(total + modules, kc["max_summaries"]) if kc["summarize"] else 0
    if args.estimate:
        print(json.dumps({"months": kc["backfill_months"], "changes": new, "code_summaries": modules, "claude_calls_at_most": calls}, indent=2))
        return
    with shared.lock(WAIT_SECONDS) as free:
        if not free:
            sys.exit("a knowledge refresh is still running; try again later")
        shared.pull()
        count, outcome = refresh(workspace, config, shared, summarize=not args.no_summarize)
    print(f"{count} change(s) recorded; {outcome}")


def cmd_kb_status(args):
    workspace, config = load_config(args.dir)
    shared = Shared(workspace, config)
    shared.require()
    info = knowledge.status(shared.dir, config)
    records = info["records"]
    print(f"records: {records['active']} active, {records['dropped']} dropped")
    for repo, count in sorted(info["by_repo"].items()):
        print(f"  {repo}: {count}")
    for name, cursor in sorted(info["cursors"].items()):
        print(f"{name}: up to {cursor.get('sha', '?')[:8]}, {cursor.get('updated_at', '?')}")


def parser():
    top = argparse.ArgumentParser(prog="sentinel", description="Shared team knowledge for AI coding agents. Use it through /sentinel, /sentinel-auto and /sentinel-init.")
    top.add_argument("--version", action="version", version=(ROOT / "VERSION").read_text().strip())
    top.add_argument("--dir", default=".", help="the workspace, or a folder in it")
    sub = top.add_subparsers(dest="command", required=True)

    def add(where, name, run, text):
        p = where.add_parser(name, help=text, description=text)
        p.set_defaults(run=run)
        return p

    add(sub, "scan", cmd_scan, "find the projects here, their roles and their tests; changes nothing")
    p = add(sub, "init", cmd_init, "connect the shared repo and write sentinel.config.yaml")
    p.add_argument("--shared-repo", metavar="URL")
    p.add_argument("--branch", help="branch of the shared repo (default main)")
    p.add_argument("--local-only", action="store_true", help="keep the knowledge on this machine")
    p.add_argument("--plan", metavar="FILE", help="a corrected `sentinel scan` result; - reads it from stdin")
    p.add_argument("--force", action="store_true", help="write an existing config again")
    add(sub, "doctor", cmd_doctor, "check the setup")

    p = add(sub, "start", cmd_start, "begin a task: update the shared repo and print what it knows about the task")
    p.add_argument("slug")
    p.add_argument("--task", required=True, help="the request in the user's words")
    p.add_argument("--scope", action="append", metavar="REPO/PATH", help="where the change will be; repeat for more")
    p.add_argument("--auto", action="store_true", help="approve every step without the user (/sentinel-auto)")
    p = add(sub, "approve", cmd_approve, "record that the spec, the Gherkin scenarios or the failing tests are approved")
    p.add_argument("slug")
    p.add_argument("gate", choices=tasks.GATES)
    p.add_argument("--user-confirmed", action="store_true", help="the user approved exactly this content")
    p.add_argument("--file", action="append", metavar="REPO/PATH", help="red: a test file; repeat for more")
    p.add_argument("--command", dest="command_line", help="red: the command that runs these tests; it must fail now and pass at the end")
    p.add_argument("--cwd", help="red: folder to run it in (default: the repo of the first file)")
    p.add_argument("--after-change", action="store_true", help="red: approve an edited test when the code is already written")
    p.add_argument("--skip", metavar="REASON", help="this change has nothing to approve in this step")
    p = add(sub, "context", cmd_context, "search the shared knowledge")
    p.add_argument("query")
    p.add_argument("--scope", action="append", metavar="REPO/PATH")
    p.add_argument("--limit", type=int, default=8)
    p = add(sub, "finish", cmd_finish, "record a finished task and share it")
    p.add_argument("slug")
    p.add_argument("--summary", required=True, help="what changed, why, and what to watch out for; - reads it from stdin")
    p.add_argument("--test", action="append", metavar="NAME", help="a file in regression/ that covers this task")
    p.add_argument("--user-confirmed", action="store_true", help="the user said the work is done")
    p.add_argument("--no-push", action="store_true")
    add(sub, "push", cmd_push, "push saved knowledge again, or finish a merge you resolved")

    kb = sub.add_parser("kb", help="the knowledge base").add_subparsers(dest="kb_command", required=True)
    p = add(kb, "refresh", cmd_kb_refresh, "record landed commits, refresh code summaries, publish")
    p.add_argument("--repo")
    p.add_argument("--no-summarize", action="store_true")
    p = add(kb, "backfill", cmd_kb_backfill, "first import of the recent history")
    p.add_argument("--estimate", action="store_true", help="only say how much there is")
    p.add_argument("--months", type=int)
    p.add_argument("--no-summarize", action="store_true")
    add(kb, "status", cmd_kb_status, "show what is recorded")
    return top


def main():
    args = parser().parse_args()
    try:
        args.run(args)
    except Conflict as e:
        print(e, file=sys.stderr)
        sys.exit(CONFLICT_EXIT)
    except SharedError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
