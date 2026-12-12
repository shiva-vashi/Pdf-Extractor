# Contributing

> Last updated: 2026-12-11

## Branches

| Branch | Purpose | How changes arrive |
|---|---|---|
| `stage` | Integration. Everything is tested here first. | Pull request from a feature branch |
| `main` | Released code. | Pull request from `stage` only |

Both branches are protected by repository rulesets: no direct pushes, no force pushes, no deletion, a pull
request with one approving review (stale approvals dismissed, conversations resolved) and a passing `All tests`
check that is up to date with the target branch. `All tests` passes when every CI job passes: Windows on Python 3.14. (Ubuntu and macOS are commented out in `build-and-test.yml`; uncomment them to test there too.)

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
[SECURITY.md](SECURITY.md), never in a public issue.

## License

By contributing you agree that your contributions are licensed under the [MIT License](LICENSE).
