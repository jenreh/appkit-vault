---
sources:
  - .github/workflows/05_publish_to_pypi.yml
  - taskfiles/Taskfile.release.yml
---

# Release

## Cut a release

```bash
task release:build -- patch
```

This bumps the version (`patch`, `minor` or `major`), commits, pushes and creates the GitHub release `v<version>`. The release starts the workflow `05_publish_to_pypi.yml`:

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
