# Security

## Reporting a vulnerability

Please do not open a public issue. Use GitHub's private vulnerability reporting for
this repository, or contact the maintainers directly.

## Secure defaults

- Secrets come from the secret provider (`.env` locally). `betterleaks` scans every commit
  and pull request.
- Dependencies are locked in `uv.lock` and audited by `task audit` and in CI. GitHub
  Actions and pre-commit hooks are pinned to commit SHAs, tool downloads to checksums,
  and Dependabot keeps them current after a 7-day cooldown.
- The dev container only mounts this project. It gets the host Docker daemon only if
  you chose `devcontainer_docker`, because that is root access to the host.

## Before you deploy

- [ ] Keep production secrets in a secret manager, not in files on the host.
- [ ] Run the service as an unprivileged user.
- [ ] Check the GitHub baseline: `scripts/github_publish.py` (or `python scripts/github_harden.py`
      for an existing repo) sets up branch protection with the `02 Security checks` jobs
      required, Dependabot, secret scanning with push protection, a CodeQL merge gate,
      AI Scan and private vulnerability reporting. Its output lists what your plan does
      not support, and the settings to turn on by hand (malware alerts, automatic
      dependency submission, scan for AI applications).
