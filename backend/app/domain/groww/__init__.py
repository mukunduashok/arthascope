"""Groww: import its exports (stocks and mutual funds; holdings statements and order histories).

Holdings statements are the broker's own record of what you hold on a date, so they are stored as snapshots
(exactly like a CAS) and anything the account held that the statement does not list is closed. Order
histories add trades the monthly CAS cannot show; net worth applies trades dated after a holding's latest
snapshot. Every import returns a report: what matched, what changed, what was added or closed and what
could not be placed (e.g. a folio the app has never seen).

Matching: stocks by ISIN; funds by folio number and scheme name (the exports carry no ISIN for funds); trades
by date (a few days of slack, since the export has order dates and a CAS has NAV dates) and units.

`files` holds the rows a reader (`app.parsers.groww`) hands over; `stocks` and `funds` import them;
`report` is what the user sees; `common` is shared. `app.domain.broker_import` is the entry point.
"""
