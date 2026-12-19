# Branching Rules

This repository only allows a defined list of branch names.

## Allowed Branch Names

- `feature/<slug>`
- `release/<version>`
- `fix/<ticket-ref-and-slug>`
- `hotfix/<slug-or-version>`
- `docs/<slug>`

## Naming Rules

- Use lowercase only.
- Use `/` exactly as shown in the allowed patterns.
- Use kebab-case for descriptive suffixes.
- Use digits and dots for versions where applicable.
- Keep names short and specific.

Examples:

- `feature/add-task-runner-docs`
- `feature/123-update-readme`
- `release/1.2.0`
- `hotfix/fix-taskfile-typo`
- `hotfix/1.2.1`

Branches that do not match the allowed names should be renamed before they are pushed or used for a pull request.
The default branch and `develop` are allowed as well.

## GitHub Rulesets

The rulesets are kept as code in `.github/rulesets/`. GitHub does not read these files
by itself. After you change one, apply it by hand under Settings → Rules → Rulesets, e.g.
by importing the JSON file and deleting the old ruleset.

The files do not contain the required `02 Security checks` jobs and the CodeQL merge gate.
Add both to "Protect branch via PR" in the GitHub settings after an import.

**Protect branch via PR** (default branch):

- Changes only through a pull request with one approving review. A new push dismisses
  earlier approvals.
- All review conversations must be resolved before merging.
- The `02 Security checks` jobs must pass, and when code scanning is available, no new
  high or critical CodeQL alert (from `.github/workflows/03_codeql.yml`) may be merged.
- No force pushes, no deletion, and no creation of the branch.
- Merge commits only.

**Enforce git-flow branch names**: GitHub refuses to create a branch whose name does not
match the allowed names above.

The repository owner (or, for an organization, its admins) can bypass both rulesets.
