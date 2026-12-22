# Changelog

## 3.0.0 (unreleased)

Sentinel is again only skills around the team's shared knowledge.

### Added

- `/sentinel-init`: connects the shared repo, scans the workspace for backend, frontend, mobile and other projects, finds the test tools of each one, and asks about what it cannot tell. Teammates get the same repo ids and answers from `repos.json` in the shared repo.
- `/sentinel-auto`: the same steps without questions. Its records are marked `auto`, not `verified`.
- `sentinel context`: search records, specs, regression tests, module summaries and guidelines together.
- Conflicts in Sentinel's own index files are merged without help.

### Changed

- `/sentinel` reads the shared knowledge, then asks you to approve or change the spec, the Gherkin scenarios and the failing tests before it writes code. It asks whether the work is done, then saves and shares. There are no tiers.
- The verified record of a task lists uncommitted files too, and leaves out files that were already changed before the task.
- Summaries are always written by headless Claude, without write access or shell commands. Set the model with `knowledge.model`.
- `sentinel finish` commits only the files of its own task in the shared repo.

### Removed

- The dashboard, API server, background service, engine, run database, approval gates, TDD cycles, model routing, orchestrator, notifications, analytics, Docker image, and the stage skills.

### Fixed

- Image names such as `icon@2x.png` no longer count as email addresses, which blocked publishing for mobile repos.

## 2.3.0

### Added

- Engine and TDD controls: confirm a parked TDD cycle whose behavior already exists, send a parked TDD cycle back to Red with a note, and resume a run whose TDD task asked a question.
- Dashboard: one-click approve on gates; requesting changes sends your feedback text directly to the agent's next brief and restarts the scenario writer when scenarios need changes.
- End-to-end QA: allow the end-to-end QA task to write its checks where its stage specifies, and verify each phase task once at a time.

### Fixed

- Engine robustness: survive a test runner that crashes before writing its report, avoid collisions with an agent's background test run, and handle findings more tolerantly.
- Task monitor: time out on running time rather than wall-clock time so paused or queued time does not count against task timeouts.
- Factory floor: readable build lanes when scenario names are long.

## 2.2.0

### Added

- Factory floor: every gate is decided on the floor. The side panel has Station, Review and Orchestrator chat tabs; specification, scenarios and acceptance are reviewed and decided in place without leaving `#/floor`, and Expand opens a full-screen review with a section list, the full text and the decision panel beside it.
- Factory floor: click a station to see its work: who runs it (with a routed or orchestrator tag), usage, and the latest task log, refreshed every 2 seconds while the task runs. The factory snapshot gains `station_tasks`.
- Orchestrator model only: new project config `routing_mode` (`per_role` | `orchestrator`) and `orchestrator` (`{runner, model}`). In orchestrator mode every role runs on that runner and model. A switch on the floor header sets it.
- Chat with the orchestrator about a run (`GET`/`POST /api/v1/runs/{slug}/chat`, `chat.message` events). The orchestrator only answers; it runs once per question in an empty temporary folder, never with permission-skipping flags, with a 180 second timeout, and replies are scrubbed. Each reply can be sent as a note to the next agent. The conversation is kept in the run's `chat.jsonl`.
- Factory floor: stations are colour tiles with icons instead of letters; working, needs-you, done, paused and not-reached states each have their own look. Animations stop when the system asks for reduced motion.

### Fixed

- Factory floor: a run that needs you (NEEDS_HUMAN) or is blocked shows the reason and an inline Resume. Before, the panel showed no reason and its only link led to a review page with no decision while the specification was a draft.
- Review screens are readable on the dark floor (contrast checked in the browser tests).

### Upgrade

- No registry migration. The new config keys are optional; without them routing works as in 2.1.

## 2.1.0

### Added

- New look across the whole dashboard, matching the 2.0 design mockup: a top navigation bar (Factory floor, New task, Approvals, Projects, Runs, Knowledge, Reports, Settings, and a More menu for Overview, Tasks and Quality) replaces the left sidebar, and a dark theme is the default (the light theme stays available).
- Factory floor: always a dark canvas; build fans out into one lane per behavior; each agent station shows its AI tool and model; station labels no longer collide with the links; an "Activity across the factory" feed; a project switcher (each project keeps its own floor); review buttons on waiting gates.
- Whole-factory pause: the Pause factory button in the header, `sentinel service pause` and `sentinel service resume`, and `GET /api/v1/factory`, `POST /api/v1/factory/pause|resume`. While paused, no new agent task starts; running tasks finish. Audited, with `factory.paused` and `factory.resumed` events.
- Factory snapshot fields `factory_paused`, `who` (runner and model per agent station) and `activity` (the last 20 events).
- Usage limits: when a provider CLI reports a usage or rate limit, the task waits (back to QUEUED with `retry_at`, parsed from the message, or `routing.limit_backoff`, default 30 minutes) instead of failing. Optional `routing.fallback` runs it once on another runner. The floor shows "Waiting for usage limit · retries HH:MM"; `task.limit_reached` notification; `sentinel resolve <slug> --retry-now` and a Retry now button.
- Fix routing: a banner and dialog on the floor and project home suggest a runner and model for each role that blocks engine-driven runs, with a YAML preview and Save; `sentinel doctor --fix-routing` does the same in a terminal.
- Usage per task: input and output tokens, cost (when the provider reports it) and wall time per agent task, on the run page, the floor side panel and Reports; `sentinel stats --usage`. Optional per-project daily budgets (`factory.budget`) stop new tasks for the day when reached (`budget.reached` notification).
- Knowledge in the flow: the New task screen shows related past changes and invariants as you type, the free slots and the queue position, and keeps drafts; the approval screens have a "Knowledge used" tab listing what the agents read. `GET /api/v1/projects/{pid}/knowledge/related`.
- Send an idea from any AI session: `sentinel run new --request-file` and `--spec-file` (an imported spec is draft v1 and still needs your approval with the typed hash), an "I already have a spec" field on Create task, and the `/sentinel-send` skill.

### Fixed

- The factory floor no longer clips the first and last stations, and the legend no longer covers the Knowledge station.
- The release test AC-OPS-01i no longer races the server's engine loop in the self-test.
- Backup restore tests no longer read the real user config folder.
- Gemini runner flags follow the real CLI (`--approval-mode auto_edit --skip-trust`, `--include-directories`, `--yolo`); the model check reports the error line instead of a stack frame.
- Accessibility: station and knowledge record buttons have names that match their visible text; scrollable blocks are keyboard focusable. Automated axe-core checks now cover every screen.

### Upgrade

- Registry migrations 0014 (usage limits), 0015 (usage per task) and 0016 (artifact provenance) are additive. Rollback: restore the registry backup taken before the upgrade; 2.0.0 ignores the new columns.

## 2.0.0

### Added

- Factory driver: the Sentinel service runs the factory loop directly (`driver: engine`), advancing runs from triage through verification without an external AI tool orchestrating the state machine.
- Triage and planner agent roles: `triage` returns the seven factors as JSON; `planner` writes `decisions.md` in its write scope for tier 3 and tier 4 runs.
- Routing preflight: engine-driven runs verify every required role routes to a CLI runner before starting; unrouted roles enter a BLOCKED state with instructions to resolve.
- Concurrency limits: `factory.max_tasks_per_project` (default 2) and `factory.max_agents` (default 4) bound running tasks, queuing surplus runs on the factory floor.
- Background service: `sentinel service start`, `stop`, `status`, `run`, `autostart`, and `sentinel stop`. Detached background service survives terminal and browser close; recovers interrupted tasks on start-up. Optional systemd user autostart on Linux.
- Per-run pause and notes: `sentinel pause <slug>` and `sentinel unpause <slug>` pause and resume task dispatch; `sentinel note <slug> <text>` sends a note into the next agent task prompt.
- Factory floor dashboard screen: visual neural-network-style station path (Intake, Triage, Spec, Gate Spec, Gherkin, Gate Gherkin, Build, Verify, Report, Gate Accept, Knowledge), live agent assignments, behavior build lanes (Red, Green, Refactor), task chips, pause and note controls, and queued runs.
- Project creation wizard: 5-step guided setup (Repositories, Detected setup, Shared knowledge, AI team, Check and create) with stack detection, command discovery, and connection testing.
- Configuration settings form: schema-driven editor for `sentinel.config.yaml` with inline validation, unified YAML diff preview, version history, and safeguards protecting repository paths and shared repo settings.
- Knowledge base dashboard page: status overview, backfill with change and agent cost estimate confirmation, manual ingest and snapshot triggers, paginated change record browser, and copy-ready CI workflow template.
- Setup and configuration API routes: `/projects/{pid}/factory`, `/detect`, `/shared/test`, `/routing/suggest`, `/projects/{pid}/config/form`, `/preview`, `/save`, `/projects/{pid}/knowledge/status`, `/records`, `/records/{key}`, `/ingest`, `/snapshot`, `/backfill/estimate`, `/backfill`, `/ci-template`.
- CLI `--driver` and `--request` options on `sentinel run new` (`engine` or `cli`).
- Knowledge base: captures changes on tracked branches of project repositories into the shared repository as structured change records and module summaries, whether made through Sentinel or direct git commits.
- Background harvest worker (`sentinel kb worker`): runs detached after accepted version 2 runs to record verified changes, run scrub checks, and auto-push only `knowledge/` and `proposals/knowledge-*` paths to the shared repository.
- Knowledge base CLI: `sentinel kb ingest` to ingest git history, `sentinel kb backfill` to index historical commits with estimate confirmation, `sentinel kb snapshot` for module summaries, and `sentinel kb status` to inspect cursors, record counts, and job queue status.
- Catch-up ingest on `sentinel sync pull`, CI workflow template for project repos (`sentinel/templates/ci/knowledge-ingest.yml`), and task prompt injection (`## Project knowledge`) for version 2 agents.
- New configuration options under `knowledge` (top-level) and `repos[].knowledge.branches`, plus `knowledge` routing role.
- New `knowledge.failed` event and local notification when background harvesting fails.

### Changed

- Dashboard-created runs now default to the factory engine driver (`factory.driver: engine`); setting `factory.driver: ai-tool` keeps 1.x orchestration behavior.
- `sentinel dashboard` starts or attaches to the background service instead of running in the foreground; new `--foreground` flag keeps the server in the foreground.
- Dashboard landing screen defaults to the Factory Floor when projects exist, with Overview at `/overview`.
- In-process verification: the service runs `sentinel verify` directly during the `VERIFYING` state.

### Fixed

- Container foreground mode: `sentinel dashboard` with `--bind` or in container environment stays in the foreground as the container main process.
- Shared repo URL validation: `/shared/test` validates that input is strictly a git URL or local path, preventing arbitrary command option injection such as `--upload-pack`.
- Notification refresh on knowledge failures: dashboard automatically refetches notifications when a `knowledge.failed` event is received.

## 1.2.4

### Changed

- A repository with no test command no longer fails the project's readiness (and so no longer disables Create task). It is a warning now: the engine asks for a test command only when a run changes that repo, and docs runs never need one.

### Fixed

- Saving a global default on Settings > Agents failed with "single_model is a project setting", because the page sent `single_model` in the global scope. It is now sent only for a project, and the checkbox is hidden in the global scope.

## 1.2.3

### Fixed

- Removing a repository and deleting a project in the dashboard were refused with "a run is active" for any project with imported 0.1 runs, because their state `LEGACY` counted as active. Only version 2 runs that are not finished block them now.

## 1.2.2

### Added

- Delete a project in the dashboard ("Delete project" on the project page, `DELETE /api/v1/projects/{id}`). It only removes the project from the dashboard; the folder, `sentinel.config.yaml` and `.sentinel` stay on disk. It is refused while a run is active and recorded in the audit.

### Changed

- The last repository of a project keeps its Remove button disabled, with a hint that a project needs at least one repository; the server messages for refused removals are shown.

## 1.2.1

### Fixed

- The release gate no longer fails on a machine without the `claude` command (`test_orchestrator_get_put` assumed it was installed). This release was built without the delete-project change that was meant to ship with it; 1.2.2 has it.

## 1.2.0

The dashboard gets provider and agent setup, project creation and a new look.

### Added

- `sentinel dashboard [provider]`: name the AI tool that orchestrates dashboard runs (a runner id such as `claude`). Without one, the installed providers are listed and you pick. While the server runs, a dashboard-created run that reaches an orchestrator step starts that tool headless (`/sentinel resume <run>`), at most 3 times per state. `SENTINEL_ORCHESTRATOR` (`none` or a runner id) skips the question.
- Settings > Providers (installed providers, a Test button, the orchestrator choice) and Settings > Agents (provider and model per role, fallback, disabled and default providers, `single_model`; for one project or as a global default that is copied into projects created later). Agent roles come from the stage prompts in `sentinel/core/stages`.
- Model choice per provider, with built-in suggestions for `claude` and `gemini`, the new optional `runners.<id>.models` config key, and a custom id.
- Create a project in the dashboard (folder picker, any number of repositories, local or shared git), register an existing folder, and add or remove repositories. `sentinel init` and the dashboard share one module.
- New API routes: `providers`, `providers/{id}/test`, `agents` (GET and PUT), `fs/dirs`, `projects` (POST), `projects/register`, `projects/{id}/repositories` (POST and DELETE), `profiles`, `orchestrator`.

### Changed

- The dashboard has a new design: tokens, light and dark themes, 44px touch targets, icons in the navigation, a phone layout.
- The API checks the CSRF header on PUT and DELETE as well as POST.
- `docs/dashboard.md` no longer calls projects, repositories and configuration read only.

## 1.1.0

The first release with version 2 runs, the local dashboard and the registry. Existing 0.1 runs and workspaces keep working; read the [migration guide](docs/migration-1.1.md) before upgrading.

### Added

- Version 2 runs with two approvals: a human approves the specification, then the Gherkin scenarios, in a terminal (the first characters of the hash must be typed) or in the dashboard. Any later change invalidates the approvals.
- TDD cycles and independent verification: one Red, Green and Refactor cycle per behavior, each phase checked by the engine within the task's write scope; verification, acceptance rules, `report.json` and `report.md`, and a human acceptance step. Agent claims are never evidence.
- Provider-neutral tasks: CLI and native adapters, fallbacks, write scopes, parallel limits, retries, timeouts, cancel and resume after an interruption.
- Local dashboard and API: `sentinel dashboard` serves a React dashboard and an HTTP API on 127.0.0.1 with a session token, Host, Origin and CSRF checks and server-sent events; works offline; keyboard and automated accessibility (axe) tested; manual screen-reader check not performed before this release (waived by the owner; accessibility feedback from real use is welcome). The dashboard UI is in the PyPI wheel (`sentinel_pipeline-1.1.0-py3-none-any.whl`) only; a `uv tool install git+https://…` install has the CLI without the dashboard UI (see [installation](docs/installation.md#the-dashboard-ui)).
- Registry `.sentinel/sentinel.db` (SQLite, WAL, migrations with a backup before each upgrade) and `sentinel doctor` health checks shared with the dashboard.
- Notifications, stats, audit export, backup: `sentinel notifications`, `sentinel stats` (lead time, acceptance rate, approval wait, provider failures, cost as reported), `sentinel audit export` and `verify` over a hash-chained append-only audit, and `sentinel backup` with verify and restore.
- A security suite (`tests/security/`) that asserts each threat and the residual risks, and a release gate (`tools/release_gate.py`).
- New config keys, all optional: `policies`, `providers`, `agents`, `tdd`, `verification`, `notifications`, per-repo `test_globs` and `production_globs`.
- One-command install: `uv tool install sentinel-pipeline` (PyPI distribution `sentinel-pipeline`; the command and the import package stay `sentinel`), and a dashboard-only Docker image, `docker run --rm -it --init -p 127.0.0.1:8765:8765 -v "$PWD":/work -v sentinel-config:/home/sentinel/.config/sentinel ghcr.io/chhunlyyy/sentinel`. New `sentinel dashboard` options `--bind 0.0.0.0` (container image only: needs `SENTINEL_CONTAINER=1` and a container marker; the server then answers only loopback and the container gateway, `--allow-peer IP` adds more), `--public-host localhost:PORT` (outside a container its port must be the server port) and `--allow-peer`. `SENTINEL_APPROVER_NAME` sets the approver display name in the container. A tag-triggered release workflow (`.github/workflows/release.yml`) is prepared for PyPI trusted publishing and GHCR.
- TDD-09: with `rules.no_permanent_frontend_tests` on, a behavior group of a client repo (role `frontend` or `mobile`) uses its Gherkin scenarios, run through the QA driver, as the Red evidence. New role `qa_red`, new optional keys `qa.scenario_run` and `qa.scenario_report`, the engine runs the scripts and records the exception (events, evidence rows, `tdd_exceptions` in the report), the `tdd` and `verification` API answers gain `red_method` and `exception`, and `sentinel resolve <slug> --refresh-config` lets a human re-snapshot the config of a parked run. Registry migration 0011.
- Guides: `docs/dashboard.md`, `docs/operations.md`, `docs/migration-1.1.md`.

### Changed

- `sentinel run new` creates a version 2 run unless `--legacy`, `--tier` or `--adhoc` is given.
- `run update`, `resume` and `stage run` are refused for version 2 runs; `run finish` on a version 2 run needs a terminal.
- `state.auto_sync_push` is off when not set (auto_sync_push off when not set; it meant on in 0.1). Configs created by 0.1 `sentinel init` contain `auto_sync_push: true` and stay on after the upgrade (`sentinel doctor` notes it); set it to `false` to stop automatic publishing. Only new 1.1.0 configs default to false. Version 2 runs never auto-push.
- `sentinel sync-adapters` writes deny rules for `approve`, `accept`, `resolve`, the dashboard command and the token file.
- `sentinel stats` keeps its 0.1 keys and adds a `v2` section.
- The skills drive version 2 runs through `sentinel next`.
- `docs/security.md` has a "Residual risks" section.

### Removed

- sentinel submit removed (use `sentinel task run` and `sentinel task complete`).

### Security

- Residual risks R1 and R3 are stated plainly in [docs/security.md](docs/security.md#residual-risks): an agent running as your OS user can drive a pseudo-terminal or read the token file (R1), and Sentinel cannot stop a provider CLI from running a command during a task (R3). Deny rules are advisory; strong separation needs another OS user or a sandbox.
- Approvals need a terminal and the typed hash prefix; the dashboard needs a session cookie, CSRF value and matching Host and Origin; the token never stays in the URL; agent environments are stripped of the token and secrets; logs, reports, exports and notifications are scrubbed (a safety net, not a guarantee); content from runs is rendered as text.
- Known limits: the scrubber is quadratic on very long lines (mitigated by cutting log lines at 8 KiB); the Flutter `tojunit` path is untested offline; the dashboard test that runs inside a network namespace needs user namespaces and is skipped where they are not allowed (pending owner run on a machine that allows them).
- Migration guide: [docs/migration-1.1.md](docs/migration-1.1.md).

## 0.1.0b7

The last 0.1 beta: the tiered pipeline of stages, run through skills and `sentinel` commands, with a shared repo for specs and regression tests.
