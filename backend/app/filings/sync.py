import logging

from ..db import SessionLocal, run_migrations
from ..entities import sync_instruments
from .ingest import sync_filings


def main() -> int:
    run_migrations()
    with SessionLocal() as session:
        sync_instruments(session)
        inserted = sync_filings(session)
    print(f"inserted={inserted}")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    raise SystemExit(main())
