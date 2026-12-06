## What and why

<!-- Keep it small; say why the change is needed. -->

## Checks

- [ ] No real financial data anywhere (code, tests, screenshots, logs): samples are synthetic or masked
- [ ] Backend: `ruff check`, `ruff format --check`, `mypy app tests`, `pytest -q -rs` pass with no skipped tests
- [ ] Frontend: `npm run check` and `npm test` pass (`npm run gen:api` run if an API model changed)
- [ ] Tests added for the new behaviour; an Alembic migration added for a schema change
- [ ] Docs updated (design doc of the area, `docs/STATUS.md` for user-visible changes)

See [CONTRIBUTING.md](../CONTRIBUTING.md). Security problems: do not open a PR; see [SECURITY.md](../SECURITY.md).
