# Contributing

> Last updated: 2026-12-15

## Branches

| Branch | Purpose | How changes arrive |
|---|---|---|
| `stage` | Integration. Everything is tested here first. | Pull request from a feature branch |
| `main` | Released code. | Pull request from `stage` only |

Both branches are protected by repository rulesets: no direct pushes, no force pushes, no deletion, a pull
request with one approving review (stale approvals dismissed, conversations resolved) and a passing `All tests`
check that is up to date with the target branch. `All tests` passes when every CI job passes: Windows on Python 3.14. (Ubuntu and macOS are commented out in `build-and-test.yml`; uncomment them to test there too.)

Pull requests into `main` must also pass `branch-rule / Source must be stage` (the source branch is `stage`) and
`version-bump / Version bumped` (`[project].version` in `pyproject.toml` is higher than on `main`).
`codeql / Analyze (python)` and `review / Dependency Review` run on pull requests to both branches.

## Workflows

| Workflow | File | Runs on |
|---|---|---|
| Build and Test | `build-and-test.yml` | Pushes and pull requests to `main`/`stage`. Kept in this repository: Windows, Python 3.14, only the `dev` group |
| Scorecard | `scorecard.yml` | Pushes to `main`, weekly. Kept in this repository |
| Workflow Lint (shared) | `actionlint.yml` | Changes to `.github/workflows/` |
| Dependency audit (shared) | `audit.yml` | Changes to `pyproject.toml`/`uv.lock`, weekly; reports only |
| CodeQL (shared) | `codeql.yml` | Pushes and pull requests to `main`/`stage`, weekly |
| Dependency Review (shared) | `dependency-review.yml` | Pull requests to `main`/`stage` |
| Enforce Branch Rule (shared) | `enforce-branch-rule.yml` | Pull requests to `main` |
| Version Bump (shared) | `version-bump.yml` | Pull requests to `main` |
| Dependabot Auto-Merge (shared) | `dependabot-auto-merge.yml` | Dependabot pull requests to `stage` (patch and minor) |
| Create Pull Request (shared) | `create-pr.yml` | **Actions › Create Pull Request › Run workflow** |
| Pull Request Body (shared) | `pr-body.yml` | After the workflows above; fills the pull request body from `CHANGELOG.md` and the checks |

The shared ones are short callers of
[shiva-vashi/shared-workflows](https://github.com/shiva-vashi/shared-workflows), pinned at `@v1`.

Organization admins can bypass these rules and push to `stage` or `main` directly. Everyone else goes through a
pull request.

## Before opening a pull request

```powershell
uv run ruff check .
uv run python -m mypy
uv run pytest tests
```

Change dependencies with `uv add` / `uv remove` (or edit `pyproject.toml` and run `uv lock`) and commit `uv.lock`.
Update `CHANGELOG.md` and the doc page for any behavior you change, and bump that page's `Last updated` date.

## Issues and security

Use the bug or feature form when opening an issue. Report vulnerabilities privately as described in
the organization's [security policy](https://github.com/shiva-vashi/.github/blob/main/SECURITY.md), never in a
public issue.

## License

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE).
