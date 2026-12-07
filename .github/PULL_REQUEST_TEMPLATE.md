## What and why

<!-- Keep it small; say why the change is needed. -->

## Checks

- [ ] No real financial data anywhere (code, tests, screenshots, logs): samples are synthetic or masked
- [ ] `make check` passes (ruff, mypy, biome, tsc, all tests with none skipped, API types, compose files)
- [ ] Tests added for the new behaviour; an Alembic migration added for a schema change
- [ ] Docs updated (the design doc of the area)

See [CONTRIBUTING.md](../CONTRIBUTING.md). Security problems: do not open a PR; see [SECURITY.md](../SECURITY.md).
