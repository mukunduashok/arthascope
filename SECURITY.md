# Security policy

ArthaScope handles sensitive financial data (bank and investment statements, Gmail access, PDF passwords), so
please report vulnerabilities privately.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting: on the repository page open **Security → Report a vulnerability**, with a
description, the affected version or commit, and steps to reproduce.
Please do not open a public issue or pull request for a security problem, and do not include real financial data,
statements, account numbers or credentials in the report; use masked or synthetic samples.

This is a personal project maintained in spare time. I aim to acknowledge a report within a week and will
coordinate a fix and disclosure with you.

## Supported versions

Only the latest commit on the default branch (and the latest published image, once images are published) is
supported.

## Running it safely

- Run it on a machine you trust. The app asks for a 6-digit PIN (set on first run) and optionally a passkey, but it is built for one owner on a
  trusted machine: keep the port on `127.0.0.1` and use Tailscale Serve for remote access, never a public port or Funnel.
  A forgotten PIN is reset on the host: `docker compose exec api python -m app.auth reset-pin`.
- Keep `.env` private and back up `ARTHASCOPE_ENCRYPTION_KEY` separately from the database.
