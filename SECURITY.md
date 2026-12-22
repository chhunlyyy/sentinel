# Security policy

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting: the **Security** tab of this repository, then **Report a vulnerability**. Include the version (`sentinel --version`), what you did, and what you expected.

Sentinel is in beta. Only the latest release receives fixes.

## What to know

- **Keep the shared repo private and limit who can push.** Agents read its rules, specs and records, and run its regression tests. Anyone who can write to it can influence your agent or run code on your machine.
- **The secret check is a safety net, not a guarantee.** Before each commit to the shared repo, Sentinel looks for tokens, keys, passwords, email addresses, home folder paths and the values in your `.env*` files. It refuses to commit when it finds one. It cannot recognize every secret or customer name.
- **Summaries send code to Claude.** A background refresh gives diffs and file lists to the `claude` command. For a diff Claude gets no tools. For a module it can read files in that repo, except `.env*`; it cannot write or run commands. Set `knowledge.summarize: false` to turn this off.
- **Approvals are a record, not a lock.** Sentinel checks that every step was approved and that the files did not change afterwards. It trusts the agent to pass on your answer. `/sentinel-auto` pushes to the shared repo without asking you.
- **Test commands run in a shell.** `sentinel approve` and `sentinel finish` run the test command the agent gives.
- **Author names are recorded, email addresses are not.**
- **Sentinel stores no credentials.** Access to the shared repo comes from your own git login. `sentinel init` refuses a URL with a password in it.
- **The skills are plain markdown** that tells your agent to run commands. Read them before you install.
