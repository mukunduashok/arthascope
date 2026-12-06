"""Background worker: runs the Gmail sync on a fixed interval."""

import logging
from datetime import UTC, datetime

from apscheduler.schedulers.blocking import BlockingScheduler

from app.analytics.networth import ValuationBusy, rebuild_history, save_valuation
from app.backup import job as backup_job_module
from app.core import heartbeat
from app.core.config import get_settings
from app.core.logs import configure_logging
from app.core.time import IST, today_ist
from app.db.session import get_session_factory
from app.gmail import jobs
from app.market.prices import update_prices

log = logging.getLogger(__name__)


def sync_job() -> None:
    try:
        jobs.run_sync(get_session_factory(), get_settings())
    except jobs.JobSkipped as exc:
        log.info("Gmail sync skipped: %s", exc)
    except Exception:
        log.exception("Gmail sync failed")


def backup_job() -> None:
    try:
        backup_job_module.run_cycle(get_session_factory(), get_settings())
    except Exception:
        log.exception("Backup cycle failed")


def market_job() -> None:
    """Fetch today's prices, then store today's valuation (net worth history)."""
    today = today_ist()
    try:
        with get_session_factory()() as session:
            update_prices(session, today)
            log.info("Valuation saved: %d positions", save_valuation(session, today))
            session.commit()
            # Past weeks the history doesn't have yet (first run, or data imported for older months).
            log.info("History backfilled: %d day(s)", rebuild_history(session, today))
            session.commit()
    except ValuationBusy:
        log.info("History backfill skipped: valuations are being written elsewhere")
    except Exception:
        log.exception("Market job failed")


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    scheduler = BlockingScheduler(timezone="UTC")
    # Runs once at startup, then every interval; never overlaps with itself.
    scheduler.add_job(
        sync_job,
        "interval",
        minutes=settings.sync_interval_minutes,
        next_run_time=datetime.now(UTC),
        max_instances=1,
        coalesce=True,
    )
    # Proves the scheduler is alive for the container health check (jobs run in other threads, so a long sync
    # does not stop it).
    scheduler.add_job(
        heartbeat.beat, "interval", seconds=heartbeat.INTERVAL_SECONDS, next_run_time=datetime.now(UTC)
    )
    # Asks the sidecar for a dump when one is due, and uploads finished ones to Drive.
    scheduler.add_job(
        backup_job, "interval", minutes=5, next_run_time=datetime.now(UTC), max_instances=1, coalesce=True
    )
    # AMFI publishes NAVs by ~21:00 IST and NSE its bhavcopy by ~19:00 IST.
    scheduler.add_job(
        market_job,
        "cron",
        hour=21,
        minute=30,
        timezone=IST,
        max_instances=1,
        coalesce=True,
        next_run_time=datetime.now(UTC),
    )
    log.info(
        "Worker started; Gmail sync every %s min, prices daily 21:30 IST", settings.sync_interval_minutes
    )
    scheduler.start()


if __name__ == "__main__":
    main()
