# appkit-vault

Local, Azure Key Vault compatible secret store for development.
Architecture and testing notes: docs/developer/.

## Before you write code
- Never guess. If you are unsure about a library, API, tool or behavior, read
  the docs first (Context7 or a matching skill), because training data can be
  out of date. If you still can't confirm it, say so.
- Before you write, change or review Python, load the `python-coding` and
  `python-clean-code` skills. They hold this project's style and design rules.

## Commands
- `task test`: pytest, coverage must stay at 80% or more.
- `task lint`: ruff (rewrites files) and ty.
- Add dependencies with `uv add`, so uv.lock stays in step.

## Things the code doesn't tell you
- `task serve` uses the same data, vault.env and port 8443 as an installed
  vault. Run `appkit-vault agent uninstall` first.
- Call GitHub with `httpx2`. `httpx` is for tests only.
- `api`, `auth`, `crypto` and `storage` must not import `ui`.
- Branch names follow BRANCHING.md, because GitHub rejects others.

## Documentation
- Write pages in `docs/` so that [pypress](https://github.com/jenreh/pypress)
  renders them. Its syntax is in `docs/user/write-pages.md` of that repo.
- When you add, rename or remove a page, update `nav` and `sidebar` in
  `docs/pypress.json`, because pypress doesn't do it for you.
- Link to files outside `docs/` with their full GitHub URL, because pypress
  serves only `docs/`.
- Use `> [!NOTE]` alerts, not `:::` containers, which GitHub shows as plain
  text. Put `<name>` placeholders in backticks, or they disappear.
- Check the result with the preview command in docs/developer/testing.md.

## Security
- No credentials or default passwords in code, since this is a secret store.
- Don't log secret values.
- Bind ports to 127.0.0.1 unless a deployment needs more.
- Use parameterized SQL.
- In workflows, pass GitHub event data to `run:` through `env:`, to prevent
  script injection.
- Pin actions by SHA, images by version and hooks by frozen SHA.

## Commits and releases
- Write Conventional Commits (`<type>(<scope>): <summary>`), because release
  notes and the version number come from them. A hook and CI check this.
- Mark every breaking change with `!` after the type and add a
  `BREAKING CHANGE: <what breaks>` footer, because the hook can't detect one
  from the diff. Breaking means a user or client has to change something: a CLI
  command or option, a `VAULT_*` setting, a default such as the port, the HTTP
  API, or stored data and keys that an older vault wrote.
- Release with `task release:build` (see docs/developer/release.md). Run
  `task release:suggest` first and show the user the suggested version. Don't
  write release notes by hand.

## Working style
- Work test-driven for every new behavior and bug fix, using the
  `test-driven-development` skill. Write the test first, run it and see it fail
  for the expected reason, then write the code that makes it pass. A test that
  never failed doesn't show that it checks anything.
- If an existing test fails, fix the code unless the test contradicts the
  intended behavior.
- Keep diffs small. Update README or docs/ when behavior changes.
- After a complex change, such as one across several modules or with new
  classes or branching, always check whether the code can be simplified, using
  the `code-simplifier` skill. Simpler code is easier to review, which matters
  in a secret store. Run `task test` again afterwards.
