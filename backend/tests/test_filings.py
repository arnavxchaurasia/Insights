from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings, settings
from app.db import Base, make_engine, run_migrations
from app.filings import (
    BseRssFilingsProvider,
    FakeFilingsProvider,
    FilingRecord,
    JsonFilingsProvider,
    classify_filing_category,
    get_filings_provider,
)
from app.models import ExchangeFiling


def test_classify_filing_category() -> None:
    assert classify_filing_category("LT wins Rs 2,500 cr order from Railways") == "order_win"
    assert classify_filing_category("Board approves capex expansion") == "capex"
    assert classify_filing_category("Interim dividend of Rs 5 per share") == "dividend"
    assert classify_filing_category("Notice of Board Meeting on Nov 30") == "board_meeting"
    assert classify_filing_category("Approval of demerger and acquisition") == "acquisition"
    assert classify_filing_category("Disclosure under Regulation 30") == "regulatory"
    assert classify_filing_category("General investor presentation") == "other"


def test_fake_and_json_filings_provider() -> None:
    now = datetime.now(UTC).replace(tzinfo=None)
    rec = FilingRecord(
        exchange="nse",  # type: ignore[arg-type]
        external_id="NSE-1",
        symbol_raw="BALRAMCHIN",
        company_raw="Balrampur Chini Mills Ltd",
        headline="Commissioning of new ethanol capacity",
        category="capex",
        attachment_url="https://nse.test/1.pdf",
        filed_at=now,
    )
    assert rec.exchange == "NSE"
    assert FakeFilingsProvider([rec]).fetch_filings() == [rec]

    with pytest.raises(ValueError, match="MI_FILINGS_JSON_URL"):
        JsonFilingsProvider(api_url=None)

    def json_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "records": [
                    {
                        "exchange": "BSE",
                        "external_id": "BSE-99",
                        "headline": "Order win worth Rs 500 cr",
                        "category": "order_win",
                        "filed_at": "2026-11-30T10:00:00Z",
                    },
                    {"exchange": "BAD", "external_id": "X"},
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(json_handler)) as client:
        rows = JsonFilingsProvider("https://filings.test/json", client=client).fetch_filings()
    assert len(rows) == 1
    assert rows[0].external_id == "BSE-99"
    assert rows[0].filed_at.tzinfo is None


def test_bse_rss_filings_provider_mock_transport() -> None:
    seen_ua: list[str] = []
    rss_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>BSE Notices</title>
    <item>
      <guid>bse-101</guid>
      <title>BEL receives defence contract worth Rs 1,200 cr</title>
      <link>https://bse.test/101.pdf</link>
      <author>Bharat Electronics Limited</author>
      <pubDate>Mon, 30 Nov 2026 09:30:00 GMT</pubDate>
    </item>
  </channel>
</rss>"""

    def ok_handler(request: httpx.Request) -> httpx.Response:
        seen_ua.append(request.headers.get("User-Agent", ""))
        return httpx.Response(200, content=rss_xml)

    with httpx.Client(transport=httpx.MockTransport(ok_handler)) as client:
        rows = BseRssFilingsProvider("https://bse.test/rss", client=client).fetch_filings()
    assert len(rows) == 1
    assert rows[0].exchange == "BSE"
    assert rows[0].external_id == "bse-101"
    assert rows[0].category == "order_win"
    assert seen_ua == [settings.user_agent]

    # 403 and malformed XML degrade gracefully to []
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(403))) as c403:
        assert BseRssFilingsProvider("https://bse.test/rss", client=c403).fetch_filings() == []

    with httpx.Client(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"not xml"))
    ) as cbad:
        assert BseRssFilingsProvider("https://bse.test/rss", client=cbad).fetch_filings() == []


def test_get_filings_provider_factory() -> None:
    assert isinstance(get_filings_provider(Settings(filings_provider="fake")), FakeFilingsProvider)
    assert isinstance(
        get_filings_provider(Settings(filings_provider="bse_rss")), BseRssFilingsProvider
    )
    assert isinstance(
        get_filings_provider(Settings(filings_provider="json", filings_json_url="https://x.test")),
        JsonFilingsProvider,
    )
    with pytest.raises(ValueError):
        get_filings_provider(Settings(filings_provider="unknown"))


def test_exchange_filings_migration_and_uniqueness(tmp_path: Path) -> None:
    db_file = tmp_path / "filings.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    run_migrations(db_url)

    engine = make_engine(db_url)
    inspector = inspect(engine)
    assert "exchange_filings" in set(inspector.get_table_names())

    mem_engine = create_engine("sqlite://")
    Base.metadata.create_all(mem_engine)
    now = datetime.now(UTC).replace(tzinfo=None)
    with Session(mem_engine) as session:
        session.add(
            ExchangeFiling(
                exchange="BSE",
                external_id="EXT-1",
                headline="First filing",
                filed_at=now,
                fetched_at=now,
            )
        )
        session.commit()
        session.add(
            ExchangeFiling(
                exchange="BSE",
                external_id="EXT-1",
                headline="Duplicate external_id",
                filed_at=now,
                fetched_at=now,
            )
        )
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
