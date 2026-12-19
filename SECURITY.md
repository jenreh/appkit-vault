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
- [ ] Check that the rulesets in [BRANCHING.md](BRANCHING.md#github-rulesets) are active, with
      the `02 Security checks` jobs required and the CodeQL merge gate on.
- [ ] Check the security settings of the GitHub repository. Not every plan has all of them.
      These should be on: Dependabot alerts and security updates, malware alerts, automatic
      dependency submission, secret scanning with push protection, AI Scan (also for AI
      applications) and private vulnerability reporting. CodeQL default setup should be off,
      because `.github/workflows/03_codeql.yml` runs CodeQL.
