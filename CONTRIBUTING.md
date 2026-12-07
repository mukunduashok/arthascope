# Contributing to ArthaScope

Thanks for helping. ArthaScope is a personal, self-hosted finance app that handles very sensitive data, so a few
rules matter more here than in most projects.

## Never share real financial data

Issues, pull requests, tests, screenshots and logs must contain **no real** statements, account or card numbers,
PANs, email addresses, balances, transactions or credentials.

- Tests use synthetic data only.
- To share a sample statement or email for a new parser, mask it first with
  [tools/mask_samples.py](tools/mask_samples.py) (offline; usage in its header) and check the result by eye.
- Blur or crop screenshots; the dashboard can hide amounts.
- Security problems go to the private address in [SECURITY.md](SECURITY.md), not to a public issue.

## Getting started

Setup, running, tests, migrations and how to add an endpoint, column, page or parser are in
[docs/development.md](docs/development.md); how each area works is in [docs/design/](docs/design). The code rules
(layering, transactions, `Decimal` for money, soft deletes, keyword-only arguments, no speculative abstractions) are
in [AGENTS.md](AGENTS.md) and [engineering_guidelines.txt](engineering_guidelines.txt). Despite the name, AGENTS.md
is the plain rule list for people too.

Tests need Docker and PostgreSQL (never SQLite or mocks). A run with skipped tests is not a passing run.

## Before you open a pull request

```bash
make setup   # once: install the dependencies
make check   # lint, all tests (starts PostgreSQL in Docker), API types, compose files
```

`make help` lists every task; `make format` fixes formatting. CI runs the same targets.

Tests need Docker and PostgreSQL (never SQLite or mocks). A run with skipped tests is not a passing run.

- Add a few focused tests with the change, next to the existing ones.
- Add dependencies with `uv add <package>`, never by editing `backend/pyproject.toml`.
- A schema change needs an Alembic migration. After changing an API model or response, run `make api-types`
  and include the regenerated `frontend/src/api/schema.ts`.
- Update the docs of the area you changed (its design doc in [docs/design/](docs/design)).
- Keep the change small and say why in the description.

By contributing you agree that your work is released under the [MIT licence](LICENSE).
