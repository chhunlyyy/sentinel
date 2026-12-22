# The knowledge base

## The shared repo

One private git repo per team, cloned to `.sentinel/shared/` in each workspace.

```
invariants.md                      rules every change must satisfy
guidelines/                        how the team works
specs/<name>.md, <name>.feature    what was agreed for a change; index.md lists them
regression/                        tests the team keeps for everyone
proposals/<name>.md                suggested rules; a person moves them to invariants.md
repos.json                         id, role and tests of each project repo
knowledge/
  index.json, cursor.json          what is recorded, and up to which commit
  repos/<repo>/summary.md          one overview per repo
  repos/<repo>/modules/<path>.md   one overview per module
  changes/<repo>/<yyyy-mm>/<key>.md   one record per change
  patterns/                        reusable patterns, written by people
```

## Records

| Provenance | Key | Where it comes from |
|---|---|---|
| `verified` | `run-<name>` | a `/sentinel` task: the user approved its steps and said it is done |
| `auto` | `run-<name>` | a `/sentinel-auto` task: the agent approved its own steps |
| `inferred` | `pr-<number>` or `p-<patch id>` | a change that landed on a tracked branch, read from git history |

Commits made during a task, before it is saved, belong to its record; when they are merged, the record notes the branch. Work committed after it was saved also gets an `inferred` record. A squash merge does too.

A change that moves from `develop` to `main` keeps one record. If its commits disappear after a force push, it is marked `dropped`, not deleted.

## When it updates

- `sentinel start` pulls the shared repo and starts a refresh in the background: new commits on the tracked branches become records, and changed modules get new summaries. The log is `.sentinel/kb-refresh.log`.
- `sentinel finish` runs the approved tests, writes the record and pushes.
- In CI, optionally: copy [`knowledge-ingest.yml`](../sentinel/templates/ci/knowledge-ingest.yml) into a project repo.

Sentinel reads the branches as your clone has them. It does not fetch your project repos.

## Two people at once

Sentinel merges its own index files and never force-pushes. If two people changed the same spec or test, `sentinel finish` exits with code 4 and lists the files. The agent resolves them and runs `sentinel push`.

## Configuration

`/sentinel-init` writes `sentinel.config.yaml`:

```yaml
version: 2
shape: fullstack-mobile
repos:
- id: web
  path: ./web
  role: frontend
  stack: next
  tests:
    unit: {tool: vitest, command: npx vitest run}
    e2e: {tool: playwright, command: npx playwright test}   # optional dir: where it runs
  knowledge:
    branches: [develop, main]    # where finished work lands; the first one is summarized
state:
  dir: .sentinel
  shared_mode: git               # or local: nothing leaves this machine
  shared_repo: git@git.example.com:team/shared.git
  shared_ref: main
knowledge:                       # optional; these are the defaults
  enabled: true                  # false: no background refresh
  auto_push: true                # false: a refresh commits but does not push
  summarize: true                # false: no diff is ever sent to a model
  model: sonnet                  # Claude model that writes the summaries
  max_summaries: 300             # Claude calls per refresh
  backfill_months: 3
  max_changes_per_ingest: 200
```

A repo that holds several projects has `parts`, each with its own `path`, `role`, `stack` and `tests`.

## Commands

The skills run these for you.

| Command | What it does |
|---|---|
| `sentinel scan` | Show the projects, roles, tests and open questions as JSON; changes nothing |
| `sentinel init` | Connect the shared repo and write the config |
| `sentinel doctor` | Check the setup |
| `sentinel start <name> --task "..."` | Begin a task and print the knowledge that fits it |
| `sentinel context "<words>"` | Search the knowledge |
| `sentinel approve <name> spec\|gherkin\|red` | Record an approval, tied to the content of the files |
| `sentinel finish <name> --summary "..."` | Record a finished task and push |
| `sentinel push` | Push again, or finish a merge you resolved |
| `sentinel kb backfill [--estimate]` | Import recent history |
| `sentinel kb refresh` | Update records and summaries now |
| `sentinel kb status` | Show what is recorded |
