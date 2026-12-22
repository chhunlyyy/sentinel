"""What the shared repo knows about a task: rules, summaries, past changes, specs and regression tests."""
import math
import re
from pathlib import Path

import yaml

import knowledge

INVARIANTS_CHARS = 12000
EXCERPT_CHARS = 700
SUMMARY_CHARS = 1200
WORD = re.compile(r"[^\W_]{3,}")
STOPWORDS = set("the and for with from that this when into not are was has have should must can will all its add new "
                "make use user users change update fix".split())


def words_of(text):
    return {w for w in WORD.findall(re.sub(r"([a-z])([A-Z])", r"\1 \2", text or "").lower()) if w not in STOPWORDS}


def body_of(text):
    try:
        return knowledge.parse_record(text)
    except (ValueError, yaml.YAMLError):
        return {}, text


def excerpt(text, limit):
    text = text.strip()
    return text if len(text) <= limit else text[:limit].rstrip() + " ..."


def quote(text, limit):
    """An excerpt as a quote, so its own headings do not mix with ours."""
    return "\n".join(f"> {line}".rstrip() for line in excerpt(text, limit).splitlines())


def documents(shared_dir):
    """Every searchable document: {kind, path, repo, title, text, files, date, provenance}."""
    shared_dir = Path(shared_dir)
    docs = []
    for key, entry in knowledge.read_index(shared_dir).items():
        path = shared_dir / (entry.get("path") or "")
        if entry.get("status") == "dropped" or not path.is_file():
            continue
        meta, body = body_of(path.read_text(errors="ignore"))
        dates = [r.get("at") or "" for r in entry.get("reached") or []]
        docs.append({"kind": "change", "path": path, "repo": entry.get("repo", ""), "repos": entry.get("repos") or [entry.get("repo", "")],
                     "title": f"{key}: {(meta or {}).get('title') or ''}", "text": body, "files": entry.get("files") or [],
                     "date": max([*dates, entry.get("date") or ""])[:10], "provenance": entry.get("provenance", "inferred")})
    for path in sorted((shared_dir / "knowledge" / "repos").glob("*/modules/**/*.md")):
        meta, body = body_of(path.read_text(errors="ignore"))
        repo, module = path.relative_to(shared_dir / "knowledge" / "repos").parts[0], (meta or {}).get("module") or path.stem
        docs.append({"kind": "module", "path": path, "repo": repo, "repos": [repo], "title": f"{repo}/{module}", "text": body,
                     "files": [f"{module}/"], "date": "", "provenance": ""})
    for kind, folder, patterns in (("spec", "specs", ("*.md", "*.feature", "*/*.md", "*/features/*.feature")), ("regression test", "regression", ("*",)),
                                   ("pattern", "knowledge/patterns", ("*.md",)), ("guideline", "guidelines", ("*.md",))):
        for pattern in patterns:
            for path in sorted((shared_dir / folder).glob(pattern)):
                if path.is_file() and path.name not in ("README.md", "index.md"):
                    docs.append({"kind": kind, "path": path, "repo": "", "repos": [], "title": path.relative_to(shared_dir / folder).as_posix(),
                                 "text": path.read_text(errors="ignore"), "files": [], "date": "", "provenance": ""})
    return docs


def touches(doc, scope):
    """True when a file of `doc` is at, above or below a scope path. A scope path starts with a repo id."""
    for path in scope:
        repo, _, inner = path.strip("/").partition("/")
        if repo not in doc["repos"]:
            continue
        inner = re.split(r"[*?\[]", inner)[0].rstrip("/")
        for name in doc["files"]:
            name = name.removeprefix(f"{repo}/").rstrip("/")
            if not inner or name == inner or name.startswith(inner + "/") or inner.startswith(name + "/"):
                return True
    return False


def search(shared_dir, query, scope=(), limit=8):
    """The documents that fit the task best: rare shared words count most, a scope match counts more than any word."""
    docs = documents(shared_dir)
    wanted = words_of(query)
    seen = [(words_of(d["title"]), words_of(d["text"][:20000]) | words_of(" ".join(d["files"]))) for d in docs]
    frequency = {w: sum(1 for title, text in seen if w in title or w in text) for w in wanted}
    ranked = []
    for doc, (title, text) in zip(docs, seen):
        score = sum(math.log(1 + len(docs) / frequency[w]) * (3 if w in title else 1) for w in wanted if w in title or w in text)
        if scope and touches(doc, scope):
            score += 20
        if score:
            ranked.append((score, doc["date"], str(doc["path"]), doc))
    ranked.sort(key=lambda r: r[:3], reverse=True)
    return [r[3] for r in ranked[:limit]]


def render(shared_dir, config, query, scope=(), limit=8):
    """The project knowledge of a task as markdown."""
    shared_dir = Path(shared_dir)
    parts = ["# Project knowledge", f"Shared repo: {shared_dir}. Excerpts are cut; open a file to read all of it."]
    invariants = shared_dir / "invariants.md"
    if invariants.is_file():
        text = invariants.read_text(errors="ignore").strip()
        cut = " (cut: read the whole file)" if len(text) > INVARIANTS_CHARS else ""
        parts.append(f"## Rules every change must satisfy{cut}\n\n{invariants}\n\n{quote(text, INVARIANTS_CHARS)}")
    scoped = {s.strip("/").split("/")[0] for s in scope}
    for repo in config.get("repos") or []:
        if scoped and repo["id"] not in scoped:
            continue
        path = shared_dir / "knowledge" / "repos" / repo["id"] / "summary.md"
        if path.is_file():
            _, body = body_of(path.read_text(errors="ignore"))
            body = body.split("## Summary", 1)[-1]
            parts.append(f"## Repo {repo['id']}\n\n{path}\n\n{quote(body, SUMMARY_CHARS)}")
    found = search(shared_dir, query, scope, limit)
    if found:
        parts.append("## Related to this task, best match first")
        for doc in found:
            label = ", ".join(x for x in (doc["kind"], doc["provenance"], doc["date"]) if x)
            parts.append(f"### {doc['title']} ({label})\n\n{doc['path']}\n\n{quote(doc['text'], EXCERPT_CHARS)}")
    else:
        parts.append("Nothing recorded matches this task yet.")
    return "\n\n".join(parts)
