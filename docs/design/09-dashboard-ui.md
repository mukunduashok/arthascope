# Design 09 — Dashboard UI (PWA)

Status: **v1 — implemented**

Details of nicknames, card cycles, the overview choice, search, totals and notes: [design 10](10-accounts-cards-overview.md).

A browser UI for what the API already does: net worth, spending, categorising transactions, and running
the data pipeline (Gmail, passwords, uploads). Works on desktop and phone, installable as a PWA.

## Goals / non-goals

- **Goals:** read your numbers at a glance; fix categories quickly; replace the `curl` steps in the README.
- **Not now:** manual assets (EPF, PPF, FD…), liabilities, AI chat — their APIs don't exist
  yet; pages get added when they do. Login is a PIN screen in front of the app (design 11); the API listens on `127.0.0.1` only (Tailscale later).

## Stack

| Choice | Why |
|---|---|
| **React 19 + TypeScript + Vite** (`frontend/`) | Component model and strict types keep a growing UI maintainable; Vite gives instant dev reloads and a small production build. |
| **Tailwind CSS v4** + a small in-house component kit (`components/ui`) | Consistent, polished look (cards, badges, segmented controls, skeletons) without a heavy UI library. |
| **TanStack Query** | All data loading is async and cached; parallel requests, background refresh, optimistic category edits, loading/error states in one place. |
| **openapi-typescript + openapi-fetch** | API types are generated from FastAPI's OpenAPI schema (`npm run gen:api`), so backend changes surface as type errors. |
| **Recharts**, **lucide-react** icons, **sonner** toasts, **React Router** | Charts, icons, notifications and routing (`/`, `/transactions?category=…`, `/spending?month=…`, `/networth`); pages are lazy-loaded. |
| Served by **FastAPI** from the built `dist/` | Same origin as `/api` → no CORS, no extra container. The Docker image builds the UI in a Node stage; Node is not in the final image. |
| PWA: `manifest.webmanifest` + small service worker caching the **app shell only** | Installable on the phone. API responses are never cached. |
| **Biome** (lint + format), **Vitest** (unit tests) | One fast tool for lint/format, same as financial-coach. |

Backend endpoints stay sync SQLAlchemy (FastAPI runs them in a thread pool, which suits a single-user
server); async is used where it matters — in the browser (all fetches) and for uploads.

## Pages

| Page | Content | API |
|---|---|---|
| **Overview** (home) | Four collapsible sections. **Summary** (open): cash balance, this month's income / spending / saved, and cards for every bank account, wallet and cash (balance, this month in / out) and credit card (spent this month). **Customize** picks which of those accounts show; until the user picks, all do, and once they have, only the ticked ones show and the cash balance and this month's income / spending / saved add up those accounts only (new accounts are not added automatically; "Reset" shows all again). The choice is household-wide, stored in `app_setting` (`overview_account_ids`). **Due in the next 30 days** (open): regular payments and income falling due or overdue, each with a ✓ to mark it done (the toast can undo it), with what is to pay and to receive (a weekly one counted each time) and a link to all of them (design 08). **Last month** (open): last month's spending against the monthly average of the three before it, with the categories that rose and fell most (each opens its transactions); counts every account like Spending, whatever Customize shows; text from a template, amounts through `useFormat` (design 08). **Transactions** (closed; loaded only when opened): the latest 10. No investments here | `GET /api/overview`, `GET` / `PUT /api/overview/accounts`, `GET /api/spending/insight`, `GET /api/recurring`, `GET /api/transactions` |
| **Transactions** | Filters in the URL: search words, category (or uncategorised only), account, tag (or untagged only), period. The page opens on the **last 30 days**; **Period** switches to This month, Last month, This year, All time or Custom dates (two date boxes), and links that carry dates (Spending, Cards) open as custom (design 10). On a phone only the search box shows until **Filters** (with a count of the ones set) unfolds the rest. **Search** matches every word (any case) against description, counterparty, UPI id, merchant, category, tag and note, and a number against the amount (either sign). **Totals** above the list cover everything the filters match, not only the loaded rows: count, money in, money out, net, under the name of the period, plus "includes ₹X of transfers and investments" (counter-account or Transfer / Investment category). **Export** (beside the filters) downloads everything the filters match as Excel or PDF (design 10). Rows grouped by day with the day's net and ordered by time; a row shows its title, details, **tags** as chips, the amount and under it the **time** (India) when known. Category is an inline dropdown that saves at once (optimistic, rolls back on error), with a dialog asking what to apply it to when the transaction has a merchant (only this transaction, past, future or all of the merchant's; "only this" is preselected) and a toast "N more from … updated". Everything else is in the row's **⋯ menu**, which keeps the row short on a phone: **Add / Edit tags** opens the tag picker (design 10); **Add a note / Edit note** opens a text box (max 1000 characters, empty removes it); **Mark as not an expense** (a debit) or **not income** (a credit) shows it beside the row's details, and **Count it again** undoes it; **Add as a regular payment** opens the regular-payment form prefilled from it (merchant's name, which you can replace, e.g. with the fund behind a NACH debit; category; amount; the transaction's date as a due date); **Rename merchant** renames it (applies to all of that merchant's transactions and is remembered for new ones, design 10); **Delete** removes the transaction after a confirmation (it leaves every list and report and a sync does not bring it back). Accounts show their nickname; "Load more" paging | `GET /api/transactions`, `GET /api/transactions/summary`, `GET /api/transactions/export`, `GET /api/categories`, `GET /api/tags`, `GET /api/accounts`, `PUT /api/transactions/{id}/category`, `PUT /api/transactions/{id}/notes`, `PUT /api/transactions/{id}/tags`, `PUT /api/transactions/{id}/merchant`, `PUT /api/transactions/{id}/excluded`, `DELETE /api/transactions/{id}` |
| **Cards** (`/cards`) | Each open credit card with its current billing cycle (dates, days to statement, spent, credits, outstanding) and a "Past cycles" table (12 cycles, each linking to that card's transactions for the cycle). The statement day (1–31, short months end on their last day) is set per card here or on the Data page. Alert emails carry purchases and refunds only, so "outstanding" is what a cycle added to the bill, not the card's balance | `GET /api/cards`, `GET /api/cards/{id}/cycles`, `PATCH /api/accounts/{id}` |
| **Spending** | Month picker (‹ Nov 2026 ›); cards: income, spending, net, savings rate; 12-month income vs spending chart (click a month to open it); bars by category; income; "not counted" (between your accounts, card bills, sent to / received from others, invested). Click a category → its transactions for that month. **Regular payments** (not tied to the month; the same for every profile): entries you added, by next due date, each with frequency, category, amount and "Due in N days" or "Overdue by N days" (red), a ✓ to mark it done (the toast can undo it), a pencil to change or rename it and a trash button to remove it; totals still due this month and this year (unpaid, overdue included) and the average a month, out and in; **Add** opens the form (name, payment or income, amount, category, how often, next due date), unfolding the card if it is folded (design 08) | `GET /api/spending/summary`, `GET /api/spending/trend`, `/api/recurring` |
| **Net worth** (`/networth`) | Total + as-of date; history chart (1M / 6M / 1Y / All; shown from the second recorded day) with change over the range; donut by asset class; split by type (bank accounts, mutual funds, stocks, bonds, NPS…) and owner; largest holdings; holdings table with search, type and owner filters and sort (top 20, then "Show all"). Follows the profile picker like every page (the subtitle names whose it is; "By owner" only under *All profiles*) and always counts every account, whatever the Overview shows | `GET /api/networth`, `GET /api/networth/history` |
| **Data** | Gmail accounts (status, last sync, errors) with Connect / Disconnect / Sync now / Backfill (the status says when a sync is running; it is polled every 2 s only while one is, and the lists refresh when it ends); sources with email counts by status and an on/off switch; PDF passwords (list, add, delete — write-only, never shown); Backup to Google Drive (connect / disconnect, status, "Back up now"; design 12); Security (PIN, passkeys; design 11); upload a statement (`nps`, `cams_cas`, `cdsl_cas`); **Tags** (every tag with its transaction count; add, rename, delete; design 10); import financial-coach CSV; "Re-run categorisation"; whose each mailbox is; emails that couldn't be read (open in Gmail, dismiss, retry); accounts & owners (people, owner per account, nickname for bank accounts, wallets and cards, nickname for each debit card of a bank account, statement day for credit cards, merge a debit-card-only account into its bank account) | `/api/gmail/*`, `/api/accounts`, `/api/people`, `/api/tags`, `POST /api/imports/{source}`, `POST /api/categories/import-fincoach`, `POST /api/categories/refresh` |

Navigation order: Overview, Transactions, Cards, Spending, Net worth, Data.

**Profiles.** A selector (sidebar; top bar on phones) picks whose numbers every page shows: one person (an
account's owner, see design 02; a mailbox's owner flows to the accounts found through it) or *All profiles*
(consolidated). The choice is remembered in the browser and sent as `owner_id` to `/api/overview`,
`/api/networth`, `/api/networth/history`, `/api/spending/*`, `/api/transactions` (list, summary and export), `/api/categories` and `/api/tags` (the counts in the Tag filter).
Accounts with no owner show only under *All profiles* (the Overview links to where owners are set).
The Data page always manages everything.

**Hidden amounts.** Every money amount (and units / prices) is masked (`₹ ••••••`, chart axes hidden)
until the user presses *Show amounts* (sidebar; eye button on phones). The state is in memory only, so a
reload starts hidden, and a reveal hides itself again after 5 minutes. This is a shoulder-surfing guard,
not access control: the API still returns the numbers.

Layout: left sidebar from 768 px, top bar + bottom tab bar on phones (the first four pages as tabs, the rest in a "More" menu); grids go 1 → 2 → 3 columns. Light/dark
follows the OS until you pick one with the toggle (remembered in the browser). Amounts in Indian format (`₹44,10,523`, short form `₹44.1L` / `₹1.2Cr` on cards);
credits green, debits default colour.

## Files

```
frontend/
  index.html, vite.config.ts, package.json, biome.json, tsconfig.json
  public/            manifest.webmanifest, sw.js, icons
  src/
    main.tsx, App.tsx          providers, routes
    api/schema.ts              generated — do not edit
    api/client.ts, keys.ts     typed client, query cache keys
    api/queries/<feature>.ts   query/mutation hooks
    components/layout/         AppShell, sidebar, MobileTabBar (4 tabs + "More"), nav.ts (page list), PageHeader
    components/ui/             Card, Stat, Button, Badge, Segmented, Switch, BarList, InlineText, Menu, Money…
    features/overview|transactions|cards|spending|networth|data/
    lib/format.ts, decimal.ts  money/number formatting (₹, lakh/crore), exact decimal sums
    lib/dates.ts, labels.ts    date and time formatting and India-time months, enum labels (each with a test)
    lib/download.ts            hands a fetched file (an export) to the browser
    lib/profile.ts, privacy.ts profile picker, hidden amounts
    lib/theme.ts, colors.ts    theme store, chart colours
```

Dev: `make dev-frontend` (Vite on :5173, proxies `/api` to :8000). After changing an API model: `make api-types`
(exports the schema with `backend/scripts/export_openapi.py`).

## Backend changes (small)

1. `main.py`: serve the built UI at `/` **after** the API routers (unknown non-API paths → `index.html`),
   so `/api/*` and `/docs` keep working. Skipped when the build folder is missing (backend-only dev).
2. `GET /api/accounts` (id, name, nickname, kind, owner, debit cards, statement day) — for the account filter and the Data page.
3. `GET /api/spending/trend?months=12` — income and spending per month in one query (shares the summary's
   classification), for the trend chart.
4. Gmail OAuth callback redirects to `/data?connected=<email>`, so Connect is a round trip in the UI.

## Foldable cards

`Card` takes an optional `collapseId`. With it the title is a button with a chevron; the body (and subtitle, which
sits outside the button so it can hold a link) show only when the card is open. Every Data-page tile and every
titled Spending and Net worth card (not the net-worth total or the stat tiles) uses it and starts closed; which
ones the user opened is kept in `localStorage` (`lib/openCards.ts`, key `arthascope-open-cards`). A tile with
something to look at shows it in the title (the Drive backup tile gets a warning icon, failed emails a count). In
Accounts & owners the account groups start folded too.

## Security

- Email descriptions and merchant names come from outside → rendered as React text (escaped); no
  `dangerouslySetInnerHTML`.
- Response headers on UI files: `Content-Security-Policy: default-src 'self'` (no inline scripts),
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.
- Every `/api` response (including refusals) carries `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`
  and `Referrer-Policy: no-referrer` (`core/headers.py`), so financial JSON is not kept by a browser or proxy.
- Logs hold no personal data: the engine hides SQL parameters (`hide_parameters=True`), a log filter replaces the
  database's own error message (which can quote the failing row) with a placeholder, and the access log drops
  query strings (OAuth codes, search text) (`core/logs.py`).
- `/docs`, `/redoc` and `/openapi.json` are served only when `ARTHASCOPE_ENABLE_DOCS=true`. `make api-types` is
  unaffected (it imports the schema directly).
- Passwords are only sent, never read back (the API already doesn't return them).
- Service worker needs a secure context: fine on `localhost`; over Tailscale use `tailscale serve` (HTTPS).

## Testing

- **Backend (pytest):** UI fallback and CSP header, unknown `/api/*` still a JSON 404, accounts, trend, nicknames, search, totals, notes, tags, export, transaction times, billing cycles, the `syncing` flag.
- **Frontend:** `make lint-frontend` (Biome + `tsc`), `make test-frontend` (Vitest: formatting, filter / period / grouping models, cache updates). There are no component or browser tests yet.
- **Manual:** each page in a desktop and a phone-sized browser against realistic data (never commit it).

## Later

- Pages for manual assets and liabilities once their APIs exist.
- AI chat panel.
