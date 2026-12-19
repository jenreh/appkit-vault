---
sources:
  - .github/workflows/05_publish_to_pypi.yml
  - taskfiles/Taskfile.release.yml
  - cliff.toml
  - scripts/check_commit_msg.py
---

# Release

## Commit messages

Commits follow [Conventional Commits](https://www.conventionalcommits.org): `<type>(<scope>): <summary>`. The types are `build`, `chore`, `ci`, `docs`, `feat`, `fix`, `perf`, `refactor`, `revert`, `style` and `test`. Mark a breaking change with `!` and say what breaks in a `BREAKING CHANGE: <what breaks>` footer. The check rejects a misspelled footer, which the release would otherwise ignore. It cannot see whether a change is breaking, so look for this in review.

A `commit-msg` hook and the CI job `Conventional Commits` check this. In an existing checkout, install the hook once with `uv run pre-commit install --install-hooks`.

## Cut a release

```bash
task release:suggest   # next version and release notes, changes nothing in the files
task release:build     # suggests the version and asks
task release:build -- minor
```

The suggested version follows the commits since the last tag: `fix` raises the patch version, `feat` the minor version. A breaking change raises the minor version before 1.0.0 and the major version after it. `cliff.toml` holds these rules and the layout of the notes.

`release:build` bumps the version, commits, pushes and creates the GitHub release `v<version>` with those notes. The release starts the workflow `05_publish_to_pypi.yml`:

| Job | Does |
|---|---|
| Test | Runs pytest on Linux. |
| Build | Checks that the tag matches `version` in `pyproject.toml`, builds wheel and sdist, and runs `appkit-vault --help` from the wheel. |
| Publish | Uploads to PyPI with trusted publishing, in the environment `pypi`. |

If a job fails, fix the cause and choose **Re-run failed jobs** on the run. A published tag cannot move, so a code fix needs a new release.

## One-time setup

The workflow stores no PyPI token. PyPI trusts the GitHub OIDC token of the `publish` job instead.

### PyPI

While the project does not exist yet, add a **pending** publisher at [pypi.org/manage/account/publishing](https://pypi.org/manage/account/publishing/). Afterwards it is under the project's **Settings > Publishing**.

| Field | Value |
|---|---|
| PyPI project name | `appkit-vault` |
| Owner | `jenreh` |
| Repository name | `appkit-vault` |
| Workflow name | `05_publish_to_pypi.yml` |
| Environment name | `pypi` |

> [!IMPORTANT]
> A pending publisher does not reserve the name. Publish soon after adding it.

### GitHub environment

The first run created the environment `pypi` without protection. In **Settings > Environments > pypi**:

- **Deployment branches and tags:** choose **Selected branches and tags** and add the tag rule `v*`.
- **Required reviewers** (optional): add yourself, so each upload waits for your approval.
