from __future__ import annotations

import logging
import signal
import time

from app.config import settings
from app.db import SessionLocal
from app.filings.ingest import sync_filings
from app.ingest import run_ingest, sync_sources

log = logging.getLogger("app.worker")


def run_once() -> None:
    """Run one synchronous ingestion + filings pass."""
    with SessionLocal() as session:
        sync_sources(session)
    run_ingest()
    if settings.filings_provider != "fake":
        with SessionLocal() as session:
            sync_filings(session)


def main() -> None:
    """Standalone background worker entrypoint (`python -m app.worker`)."""
    logging.basicConfig(level=logging.INFO)
    running = True

    def _stop(_signum: int, _frame: object) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    interval = max(30, int(getattr(settings, "poll_interval_seconds", 300)))
    log.info("worker started (interval=%ss)", interval)
    while running:
        try:
            run_once()
            log.info("worker run_once completed")
        except Exception:
            log.exception("worker run_once failed")
        time.sleep(interval)


if __name__ == "__main__":
    main()
