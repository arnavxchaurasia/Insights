import json
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class Source(Base):
    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    url: Mapped[str] = mapped_column(String(1000), unique=True)
    category: Mapped[str] = mapped_column(String(50), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    etag: Mapped[str | None] = mapped_column(String(500))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_status: Mapped[str | None] = mapped_column(String(300))


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("sources.id"), index=True)
    url: Mapped[str] = mapped_column(String(2000))
    url_hash: Mapped[str] = mapped_column(String(64), unique=True)
    title: Mapped[str] = mapped_column(String(1000))
    summary: Mapped[str] = mapped_column(Text, default="")
    # All datetimes are stored as naive UTC.
    published_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)
    cluster_id: Mapped[str | None] = mapped_column(String(64), index=True, nullable=True)

    source: Mapped[Source] = relationship()
    tag: Mapped[ArticleTag | None] = relationship(
        back_populates="article", uselist=False, cascade="all, delete-orphan"
    )
    impact: Mapped[ArticleImpact | None] = relationship(
        back_populates="article", uselist=False, cascade="all, delete-orphan"
    )


class ArticleTag(Base):
    __tablename__ = "article_tags"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), unique=True, index=True
    )
    event_type: Mapped[str] = mapped_column(String(50), index=True, default="other")
    sectors_json: Mapped[str] = mapped_column(Text, default="[]")
    companies_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime)

    article: Mapped[Article] = relationship(back_populates="tag")

    @property
    def sectors(self) -> list[str]:
        try:
            return json.loads(self.sectors_json)
        except Exception:
            return []

    @property
    def companies(self) -> list[str]:
        try:
            return json.loads(self.companies_json)
        except Exception:
            return []


class ArticleImpact(Base):
    __tablename__ = "impacts"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"), unique=True, index=True
    )
    first_order_json: Mapped[str] = mapped_column(Text, default="[]")
    second_order_json: Mapped[str] = mapped_column(Text, default="[]")
    horizon: Mapped[str] = mapped_column(String(50), default="1-4q")
    confidence: Mapped[float] = mapped_column(Float)
    evidence: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime)

    article: Mapped[Article] = relationship(back_populates="impact")

    @property
    def first_order(self) -> list[dict[str, Any]]:
        try:
            val = json.loads(self.first_order_json)
            return val if isinstance(val, list) else []
        except Exception:
            return []

    @property
    def second_order(self) -> list[dict[str, Any]]:
        try:
            val = json.loads(self.second_order_json)
            return val if isinstance(val, list) else []
        except Exception:
            return []


class Subscription(Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        UniqueConstraint("kind", "identifier", name="uq_subscriptions_kind_identifier"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(200))
    identifier: Mapped[str] = mapped_column(String(1000))
    category: Mapped[str] = mapped_column(String(50), index=True, default="news")
    role_tag: Mapped[str] = mapped_column(String(40), index=True, default="news")
    poll_interval_sec: Mapped[int] = mapped_column(Integer, default=900)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    added_by: Mapped[str] = mapped_column(String(20), default="seed")
    etag: Mapped[str | None] = mapped_column(String(500))
    last_modified: Mapped[str | None] = mapped_column(String(100))
    last_fetched_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_status: Mapped[str | None] = mapped_column(String(300))
    last_latency_ms: Mapped[int | None] = mapped_column(Integer)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    items_24h: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class InstitutionalFlow(Base):
    __tablename__ = "institutional_flows"
    __table_args__ = (
        UniqueConstraint(
            "trade_date",
            "investor_type",
            "segment",
            name="uq_flow_date_investor_segment",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    investor_type: Mapped[str] = mapped_column(String(10), index=True)
    segment: Mapped[str] = mapped_column(String(30), index=True, default="cash")
    gross_buy_cr: Mapped[float] = mapped_column(Float)
    gross_sell_cr: Mapped[float] = mapped_column(Float)
    net_cr: Mapped[float] = mapped_column(Float)
    source_name: Mapped[str] = mapped_column(String(120))
    source_url: Mapped[str] = mapped_column(String(500), default="")
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)


class Instrument(Base):
    __tablename__ = "instruments"

    id: Mapped[int] = mapped_column(primary_key=True)
    isin: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    nse_symbol: Mapped[str | None] = mapped_column(
        String(30), unique=True, index=True, nullable=True
    )
    bse_code: Mapped[str | None] = mapped_column(String(20), unique=True, index=True, nullable=True)
    company_name: Mapped[str] = mapped_column(String(200), index=True)
    canonical_sector: Mapped[str | None] = mapped_column(String(80), index=True, nullable=True)
    mcap_tier: Mapped[str] = mapped_column(String(20), default="unknown")
    mcap_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime)

    @property
    def aliases(self) -> list[str]:
        try:
            val = json.loads(self.aliases_json)
            return [str(x) for x in val] if isinstance(val, list) else []
        except Exception:
            return []


class ExchangeFiling(Base):
    __tablename__ = "exchange_filings"

    id: Mapped[int] = mapped_column(primary_key=True)
    exchange: Mapped[str] = mapped_column(String(10), index=True)
    external_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    symbol_raw: Mapped[str] = mapped_column(String(120), default="")
    company_raw: Mapped[str] = mapped_column(String(250), default="")
    headline: Mapped[str] = mapped_column(String(1000))
    category: Mapped[str] = mapped_column(String(40), index=True, default="other")
    attachment_url: Mapped[str] = mapped_column(String(1000), default="")
    filed_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime)

    instrument: Mapped[Instrument | None] = relationship()


class EconomicEvent(Base):
    __tablename__ = "economic_events"
    __table_args__ = (
        UniqueConstraint(
            "event_date",
            "title",
            "country",
            name="uq_econ_event_date_title_country",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_date: Mapped[date] = mapped_column(Date, index=True)
    country: Mapped[str] = mapped_column(String(20), index=True, default="IN")
    category: Mapped[str] = mapped_column(String(40), index=True)
    title: Mapped[str] = mapped_column(String(200))
    importance: Mapped[str] = mapped_column(String(20), default="high")
    source_name: Mapped[str] = mapped_column(String(120), default="Scheduled Release")
    notes: Mapped[str] = mapped_column(Text, default="")


class CorporateAction(Base):
    __tablename__ = "corporate_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("exchange_filings.id", ondelete="SET NULL"),
        unique=True,
        index=True,
        nullable=True,
    )
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    action_type: Mapped[str] = mapped_column(String(30), index=True)
    amount_or_ratio: Mapped[str] = mapped_column(String(100), default="")
    ex_date: Mapped[date | None] = mapped_column(Date, index=True, nullable=True)
    record_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    headline: Mapped[str] = mapped_column(String(1000), default="")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)

    instrument: Mapped[Instrument | None] = relationship()


class OrderCapexEvent(Base):
    __tablename__ = "order_capex_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("exchange_filings.id", ondelete="SET NULL"),
        unique=True,
        index=True,
        nullable=True,
    )
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    event_kind: Mapped[str] = mapped_column(String(20), index=True)
    value_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    materiality_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    material_order: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    headline: Mapped[str] = mapped_column(String(1000), default="")
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)

    instrument: Mapped[Instrument | None] = relationship()


class InsiderActivity(Base):
    __tablename__ = "insider_activity"

    id: Mapped[int] = mapped_column(primary_key=True)
    filing_id: Mapped[int | None] = mapped_column(
        ForeignKey("exchange_filings.id", ondelete="SET NULL"),
        unique=True,
        index=True,
        nullable=True,
    )
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    activity_type: Mapped[str] = mapped_column(String(30), index=True)
    party_name: Mapped[str] = mapped_column(String(200), default="")
    value_cr: Mapped[float | None] = mapped_column(Float, nullable=True)
    disclosed_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    headline: Mapped[str] = mapped_column(String(1000), default="")
    source_url: Mapped[str] = mapped_column(String(1000), default="")

    instrument: Mapped[Instrument | None] = relationship()


class DemandSignal(Base):
    __tablename__ = "demand_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int | None] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=True,
    )
    trigger_type: Mapped[str] = mapped_column(String(40), index=True)
    theme: Mapped[str] = mapped_column(String(120), index=True)
    direction: Mapped[str] = mapped_column(String(20), default="up")
    magnitude: Mapped[str] = mapped_column(String(80), default="")
    horizon: Mapped[str] = mapped_column(String(30), default="1-4q")
    evidence: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class PolicySignal(Base):
    __tablename__ = "policy_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int | None] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=True,
    )
    authority: Mapped[str] = mapped_column(String(40), index=True)
    action_type: Mapped[str] = mapped_column(String(40), index=True)
    sectors_json: Mapped[str] = mapped_column(Text, default="[]")
    effective_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    summary: Mapped[str] = mapped_column(Text, default="")
    evidence: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class CreditTradeSignal(Base):
    __tablename__ = "credit_trade_signals"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int | None] = mapped_column(
        ForeignKey("articles.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=True,
    )
    signal_type: Mapped[str] = mapped_column(String(40), index=True)
    agency_or_authority: Mapped[str] = mapped_column(String(60), default="")
    entity_or_sector: Mapped[str] = mapped_column(String(150), default="")
    direction: Mapped[str] = mapped_column(String(20), default="mixed")
    evidence: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(80), index=True)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(30), index=True)
    tokens_used: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class LlmDeadLetter(Base):
    __tablename__ = "llm_dead_letters"

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_name: Mapped[str] = mapped_column(String(80), index=True)
    ref_type: Mapped[str] = mapped_column(String(30), default="article")
    ref_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    prompt_summary: Mapped[str] = mapped_column(String(500), default="")
    raw_output: Mapped[str] = mapped_column(Text, default="")
    error_message: Mapped[str] = mapped_column(Text, default="")
    replayed: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, index=True)


class Theme(Base):
    __tablename__ = "themes"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(150))
    description: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)


class ValueChainRole(Base):
    __tablename__ = "value_chain_roles"
    __table_args__ = (UniqueConstraint("theme_id", "role_name", name="uq_theme_role_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    theme_id: Mapped[int] = mapped_column(ForeignKey("themes.id", ondelete="CASCADE"), index=True)
    role_name: Mapped[str] = mapped_column(String(120))
    description: Mapped[str] = mapped_column(Text, default="")


class DependencyEdge(Base):
    __tablename__ = "dependency_edges"

    id: Mapped[int] = mapped_column(primary_key=True)
    theme_id: Mapped[int] = mapped_column(ForeignKey("themes.id", ondelete="CASCADE"), index=True)
    role_id: Mapped[int] = mapped_column(
        ForeignKey("value_chain_roles.id", ondelete="CASCADE"), index=True
    )
    instrument_id: Mapped[int | None] = mapped_column(
        ForeignKey("instruments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    exposure_type: Mapped[str] = mapped_column(String(30), index=True, default="direct")
    evidence_url: Mapped[str] = mapped_column(String(1000), default="")
    evidence_quote: Mapped[str] = mapped_column(Text, default="")
    verification_status: Mapped[str] = mapped_column(
        String(30), index=True, default="pending_review"
    )
    created_at: Mapped[datetime] = mapped_column(DateTime)

    instrument: Mapped[Instrument | None] = relationship()
    theme: Mapped[Theme] = relationship()


class ResearchJob(Base):
    __tablename__ = "research_jobs"

    id: Mapped[int] = mapped_column(primary_key=True)
    job_type: Mapped[str] = mapped_column(String(60), index=True)
    theme_slug: Mapped[str] = mapped_column(String(80), index=True, default="")
    status: Mapped[str] = mapped_column(String(30), index=True, default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime)
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class ResearchTask(Base):
    __tablename__ = "research_tasks"
    __table_args__ = (UniqueConstraint("job_id", "step_index", name="uq_research_job_step"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    job_id: Mapped[int] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="CASCADE"), index=True
    )
    step_index: Mapped[int] = mapped_column(Integer)
    step_name: Mapped[str] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(30), index=True, default="pending")
    cursor: Mapped[str] = mapped_column(String(200), default="")
    checkpoint_json: Mapped[str] = mapped_column(Text, default="{}")
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class CompanyFact(Base):
    __tablename__ = "company_facts"

    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(
        ForeignKey("instruments.id", ondelete="CASCADE"), index=True
    )
    fact_type: Mapped[str] = mapped_column(String(40), index=True)
    segment_or_unit: Mapped[str] = mapped_column(String(120), default="")
    value_text: Mapped[str] = mapped_column(String(120))
    as_of_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    source_url: Mapped[str] = mapped_column(String(1000), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Finding(Base):
    __tablename__ = "findings"

    id: Mapped[int] = mapped_column(primary_key=True)
    theme: Mapped[str] = mapped_column(String(120), index=True)
    sector: Mapped[str] = mapped_column(String(80), index=True, default="")
    direction: Mapped[str] = mapped_column(String(20), default="mixed")
    title: Mapped[str] = mapped_column(String(240))
    summary: Mapped[str] = mapped_column(Text, default="")
    significance_score: Mapped[float] = mapped_column(Float, index=True)
    confidence: Mapped[float] = mapped_column(Float)
    contradiction_count: Mapped[int] = mapped_column(Integer, default=0)
    contradictions_json: Mapped[str] = mapped_column(Text, default="[]")
    evidence_json: Mapped[str] = mapped_column(Text, default="[]")
    affected_tickers_json: Mapped[str] = mapped_column(Text, default="[]")
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime)


class FindingOutcome(Base):
    __tablename__ = "finding_outcomes"

    id: Mapped[int] = mapped_column(primary_key=True)
    finding_id: Mapped[int] = mapped_column(
        ForeignKey("findings.id", ondelete="CASCADE"), index=True
    )
    horizon_days: Mapped[int] = mapped_column(Integer, index=True)
    ticker: Mapped[str] = mapped_column(String(30), index=True)
    return_pct: Mapped[float] = mapped_column(Float)
    benchmark_return_pct: Mapped[float] = mapped_column(Float)
    alpha_pct: Mapped[float] = mapped_column(Float)
    hit: Mapped[bool] = mapped_column(Boolean, default=False)
    captured_at: Mapped[datetime] = mapped_column(DateTime)


class UserAccount(Base):
    __tablename__ = "user_accounts"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_id: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(200), default="")
    display_name: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime)


class Watchlist(Base):
    __tablename__ = "watchlists"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("user_accounts.id", ondelete="CASCADE"), unique=True, index=True
    )
    sectors_json: Mapped[str] = mapped_column(Text, default="[]")
    tickers_json: Mapped[str] = mapped_column(Text, default="[]")
    themes_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime)


class MarketTick(Base):
    __tablename__ = "market_ticks"
    __table_args__ = (UniqueConstraint("symbol", "trade_date", name="uq_market_ticks_sym_date"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(30), index=True)
    name: Mapped[str] = mapped_column(String(120))
    asset_class: Mapped[str] = mapped_column(String(30), index=True)
    region: Mapped[str] = mapped_column(String(20), default="GLOBAL")
    trade_date: Mapped[date] = mapped_column(Date, index=True)
    close: Mapped[float] = mapped_column(Float)
    change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_name: Mapped[str] = mapped_column(String(120), default="FRED")
    fetched_at: Mapped[datetime] = mapped_column(DateTime)


class SystemSetting(Base):
    __tablename__ = "system_settings"

    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text, default="{}")
    updated_at: Mapped[datetime] = mapped_column(DateTime)
