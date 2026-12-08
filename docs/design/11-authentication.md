# Design 11 — Authentication

Status: **implemented** (migration `0010`).

Code: `domain/auth.py`, `domain/passkeys.py`, `api/auth.py` (+ `require_login` in `api/deps.py`), `app/auth.py`
(host command), `frontend/src/features/auth/`, `features/data/Security.tsx`. Tables: design 02.

## Decisions

| Decision | Why |
|---|---|
| Login is mandatory; there is no switch to turn it off | Remote access (Tailscale) and a LAN must never meet an open API |
| One owner, one **6-digit PIN**, chosen on first run | Matches how the app is used; no accounts to manage |
| PIN stored as a salted scrypt hash; checked only through the API, behind a throttle | 6 digits fall to offline guessing, so the hash is never the only defence |
| Throttle: 5 wrong PINs in a row, then a lock of 30 s doubling per miss up to 1 h (global, kept in the DB) | Stops brute force; a lock can be waited out, and passkeys still work during it |
| **Passkeys** (WebAuthn) give fingerprint / face / device unlock; user verification is required | The biometric never leaves the device; the server keeps only a public key |
| Session: random token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` over https); only its hash is stored; signed out after 15 min idle | Lax, not Strict, so the return from Google's consent screen stays signed in |
| Every router except `auth` is mounted with `require_login`; `/api/health` and the public backup routes (`backup.public`: the first-screen restore from Drive and the shared Google return) stay open | One place enforces it; the health check is for Docker; restore must work before any PIN exists (the API refuses it once one is set) |
| PIN reset is a **host command**, not an endpoint | Whoever can run Docker on the host already controls the database; a remote reset would be a bypass |

## Flows

- **First run:** `GET /api/auth/status` says `setup_required`; the UI asks for a PIN twice and calls
  `POST /api/auth/setup` (refused once a PIN exists). Open the app yourself right after starting it, before it is
  reachable from anywhere else.
- **Sign in:** `POST /api/auth/login {pin}` → cookie; 401 wrong, 429 locked (`Retry-After`). With a passkey:
  `passkeys/login-options` then `passkeys/login`.
- **Change PIN:** Data page → Security, or `POST /api/auth/pin`. Needs the current PIN; every other browser is
  signed out, this one stays.
- **Add a passkey:** signed in, Data page → Security → Add (`passkeys/register-options`, `POST passkeys`).
  Remove it there too.
- **Sign out:** `POST /api/auth/logout`; the UI also drops its cached data. It removes every cached query except
  `auth` (`dropCachedData`); `QueryClient.clear()` would detach the sign-in gate from the `auth` query and the
  screen would not change after a successful sign-in.
- **Expired login:** any 401 makes the UI re-check `status` and show the PIN screen.
- **Forgot the PIN:** `docker compose exec api python -m app.auth reset-pin`. It asks for a new PIN, signs every
  browser out and deletes all passkeys.

## Passkeys and addresses

A passkey is bound to the host name it was created on. `http://localhost:8000` and a Tailscale name
(`https://name.tailnet.ts.net`) are different, so add one per address. The relying-party id and expected origin
come from the request's `Host` (already checked against the allowed hosts, `ARTHASCOPE_ALLOWED_HOSTS`) and
`X-Forwarded-Proto`. Browsers only allow WebAuthn on https or `localhost`, so over Tailscale use Tailscale Serve
(it provides the certificate); a plain `http://<LAN ip>` can use the PIN only. Pending challenges live in memory
(the API is one process) for 2 minutes and are single-use.

## Not covered

No multi-user accounts, no recovery codes, no TOTP. The first-run PIN can be claimed by whoever reaches the
port first, so keep the port on `127.0.0.1` until it is set.
