---
name: sentinel-init
description: Sets Sentinel up in a project. Connects the team's private shared repo, scans the folder to see whether it is backend, frontend, mobile or full stack, finds the test tools of each part, and asks the user about anything it cannot tell. Use after installing Sentinel, when asked to set up or connect Sentinel, when sentinel.config.yaml is missing, or when the project's repos or tests changed.
---

Set Sentinel up with the user. The scan finds the facts; the user decides what it cannot tell. Ask your questions together, in your tool's question prompt if it has one, each with your suggested answer.

## 1. Check the command

Run `sentinel scan` in the workspace: the folder that holds all the project's repos, or the repo itself when there is only one. If the command is missing or does not know `scan`, install the current version with `uv tool install --upgrade sentinel-pipeline` (or `pipx install sentinel-pipeline`). The scan changes nothing.

If `sentinel.config.yaml` exists, tell the user what it holds and what the scan finds now. Continue with `--force` only if they want it written again. The old file is kept as `sentinel.config.yaml.bak`.

## 2. Get the shared repo

Ask for the git URL of the team's shared repo. It is a private repo that holds the team's rules, specs, tests and knowledge.

- They have none: they create an empty private repo on their git server and give you the URL.
- They work alone or only want to try it: use `--local-only`.

Never accept a URL with a password or token in it. Access comes from the user's own git login.

## 3. Connect

```bash
sentinel init --shared-repo <url>
```

With nothing to ask, this writes the config and you go to step 5. Otherwise it connects the shared repo, prints the scan as JSON and writes no config. Answers a teammate already gave are filled in.

## 4. Settle the questions

First look for the answer yourself: the README, build files, CI config and folder names. Ask the user only what is still unclear.

- **`role`:** use one of the listed choices. Leave a repo out if it is old or not part of the project.
- **`git`:** Sentinel needs git history. Ask before you run `git init`, or leave the folder out.
- **`tests`:** the test tool depends on the kind of project:

| Kind | Unit tests | End-to-end tests |
|---|---|---|
| Web frontend | Vitest or Jest | Playwright (or an existing Cypress) |
| Flutter | `flutter test` | `integration_test` (or an existing Patrol) |
| React Native, Expo | Jest | Maestro (or an existing Detox) |
| Android | JUnit | Espresso or Maestro |
| iOS | XCTest with `xcodebuild test` | XCUITest or Maestro |
| Backend | the stack's own: JUnit, pytest, `go test`, ... | API tests against the running service |

Keep a tool the project already uses. Playwright drives browsers, so do not suggest it for a native app. When something is missing, offer three choices: set it up now, give the command, or go without.

Set a tool up only after a yes. Use its official installer, add one small real test, and run it. Do not record a command you have not seen work, unless the user gave it to you.

Save the printed JSON to a temporary file and correct it: set each `role`, remove repos that are left out, and fill in `tests`. An entry looks like `"e2e": {"tool": "playwright", "command": "npx playwright test"}`, with an optional `"dir"` when it runs from another folder. Check `knowledge.branches` too: these are the branches where finished work lands. Show the user the final list of repos, roles and tests, then run:

```bash
sentinel init --shared-repo <url> --plan <file>
```

## 5. Import the history

Run `sentinel kb backfill --estimate`. It shows how many recent changes and code summaries there are, and how many Claude calls that takes at most. Tell the user, and ask:

- with written summaries: `sentinel kb backfill`. It can take a while, so run it in the background if you can;
- without Claude calls: `sentinel kb backfill --no-summarize`;
- if the diffs may never go to a model, also set `knowledge: {summarize: false}` in `sentinel.config.yaml`.

If there is nothing new to import, skip this step.

## 6. Check

Run `sentinel doctor` and fix what it reports. Then tell the user what was set up, in a few lines: the repos with their roles, the test tools, and the shared repo. From now on they work with `/sentinel <task>`, where they approve each step, or `/sentinel-auto <task>`, where the agent does. Teammates run `/sentinel-init` with the same URL.
