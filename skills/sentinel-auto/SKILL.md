---
name: sentinel-auto
description: Does a task like the sentinel skill, but approves the spec, the Gherkin scenarios and the failing tests itself, and saves the result to the shared repo without asking. Use only when the user asks for /sentinel-auto, or asks to run Sentinel automatically or without approvals.
---

Load the `sentinel` skill and follow it, with the differences below. If it is not installed, add it with `npx skills@latest add chhunlyyy/sentinel`.

By choosing this skill the user gave their approval for the whole task, including the push to the shared repo. It covers nothing outside the task.

- **Start:** add `--auto` to `sentinel start`. Leave `--user-confirmed` out of every command.
- **Agree:** write the spec, the scenarios and the failing tests as usual, but do not stop to ask. Before each `sentinel approve`, check the content like a strict reviewer: does it match the request, follow every rule in `invariants.md`, and cover the invalid, empty, permission and failure cases? Fix what you find, then approve.
- **Open questions:** choose the safest reading that fits the request and the existing code. Write it in the spec as `Assumption: ...`.
- **Done:** do not ask "Is this done?". Finish when the approved tests and the repo's other tests pass and you have reviewed your own diff. The record is marked `auto`, so the team can see that no person approved it.

Stop and ask the user only when:

- the work needs something destructive or hard to undo, such as deleting data, a production change or a new paid service;
- no reading of the request is safe to assume;
- the tests still fail after you have tried what you reasonably can. Then do not run `sentinel finish`.

At the end, tell the user what you built, every assumption you made, the test results, and what was saved.
