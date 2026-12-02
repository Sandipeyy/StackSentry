# Contributing

Thanks for considering a contribution to StackSentry.

## Before opening a pull request

1. Check existing issues and pull requests to avoid duplicate work.
2. Keep changes focused and explain the problem they solve.
3. Add or update tests for behavior changes.
4. Run `ruff check .` and `pytest -q` locally.
5. Update documentation when commands, configuration, or behavior change.

## Development setup

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

## Pull requests

- Use a clear title describing the change.
- Include a short rationale and testing notes.
- Do not include credentials, API tokens, personal data, or real monitoring databases.
- Avoid unrelated formatting or dependency changes.

By contributing, you agree that your contributions are provided under the project's MIT license.
