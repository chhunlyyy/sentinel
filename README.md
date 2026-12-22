# Sentinel

[![PyPI](https://img.shields.io/pypi/v/sentinel-pipeline?label=PyPI)](https://pypi.org/project/sentinel-pipeline/) [![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/chhunlyyy/sentinel/blob/main/LICENSE)

**Shared team knowledge for AI coding agents.**

Your agent starts every task by reading what the team already knows: the project rules, past changes, specs and code summaries. When you say the work is done, it saves what it learned to one private git repo. The next task, and the next teammate, starts smarter.

Sentinel is three skills and a small command. There is no server and no dashboard.

| Skill | What it does |
|---|---|
| `/sentinel <task>` | You stay in the loop: approve or request changes to the spec, the Gherkin scenarios and the failing tests, before any code is written |
| `/sentinel-auto <task>` | The same steps, but the agent approves them itself and saves without asking |
| `/sentinel-init` | Connects the shared repo, scans the project (backend, frontend, mobile or full stack) and its test tools, and asks about anything it cannot tell |

## Install

You need Python 3.10+ on Linux or macOS, git, [uv](https://docs.astral.sh/uv/) or pipx, and Node for `npx`.

```bash
uv tool install sentinel-pipeline                          # the `sentinel` command
npx skills@latest add chhunlyyy/sentinel -a claude-code    # the skills
```

Then open your project in Claude Code and run `/sentinel-init`. Have the URL of an empty private git repo ready; it becomes your team's shared repo. Teammates run `/sentinel-init` with the same URL.

## How it works

```
/sentinel <task>                       /sentinel-auto approves the steps marked * itself
  read    update the shared repo; show the rules, records, specs and tests that fit the task
  spec    what will be built *
  gherkin the scenarios it must satisfy *
  red     tests for them that fail *
  build   write the code until those tests pass
  done    "Is this done?" *
  save    write the record, spec, regression tests and proposed rules
  share   check for secrets, then push to the shared repo
```

An approval belongs to the exact content you saw. If the agent edits an approved spec or test, it has to ask you again.

Changes made without Sentinel count too: it records what lands on your main branches from git history. See [the knowledge base](docs/knowledge.md).

Sentinel never commits or pushes in your project repos. It pushes only to the shared repo.

## Tests

`/sentinel-init` finds the test tools of each part of the project and writes them to `sentinel.config.yaml`. A web frontend gets browser tests such as Playwright. A mobile app gets a tool that can drive a native app, such as Flutter `integration_test` or Maestro. If something is missing, it asks before it sets anything up.

## Upgrading from 2.x

Version 3 removes the dashboard, service, engine, approval gates and stage skills. Your shared repo keeps working as it is.

1. Stop the old service: `sentinel stop`.
2. Upgrade: `uv tool install --upgrade sentinel-pipeline`.
3. Delete the old `sentinel-*` stage skills from your AI tool, then add the new ones.
4. Run `/sentinel-init`. It keeps your repo ids and branches, and saves the old config as `sentinel.config.yaml.bak`.

Old runs in `.sentinel/runs/` and `.sentinel/sentinel.db` are not read any more. Delete them when you no longer need them.

## More

[Knowledge base and configuration](docs/knowledge.md) · [Security](SECURITY.md) · [Changelog](CHANGELOG.md) · MIT licensed
