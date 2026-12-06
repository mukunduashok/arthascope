"""AI: chat history, RAG knowledge, long-term memory, agent runs, insights and notifications."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import PERCENT, Base, TimestampsMixin, str_enum
from app.db.enums import (
    AgentTrigger,
    DeliveryStatus,
    DocumentKind,
    FactKind,
    FactSource,
    InsightKind,
    InsightStatus,
    MessageRole,
    NotificationChannel,
    RunStatus,
    Severity,
)


class Conversation(TimestampsMixin, Base):
    __tablename__ = "conversation"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str | None] = mapped_column(String(200))


class Message(Base):
    __tablename__ = "message"
    __table_args__ = (Index("ix_message_conversation", "conversation_id", "id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[int] = mapped_column(ForeignKey("conversation.id", ondelete="CASCADE"))
    role: Mapped[MessageRole] = mapped_column(str_enum(MessageRole))
    content: Mapped[str] = mapped_column(Text)
    tool_calls: Mapped[list[Any] | None] = mapped_column(JSONB)
    model: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Document(TimestampsMixin, Base):
    """A source of knowledge for RAG: statement summary, fund factsheet, tax rule, note..."""

    __tablename__ = "document"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[DocumentKind] = mapped_column(str_enum(DocumentKind))
    title: Mapped[str] = mapped_column(String(300))
    source_uri: Mapped[str | None] = mapped_column(String(500))
    content_hash: Mapped[str] = mapped_column(String(64), unique=True)  # skip re-embedding unchanged docs
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class Chunk(Base):
    """A piece of a document with its embedding. Vector size is not fixed, so changing the embedding
    model needs no migration (search filters on `embedding_model`)."""

    __tablename__ = "chunk"
    __table_args__ = (
        UniqueConstraint("document_id", "ordinal"),
        Index("ix_chunk_tsv", "tsv", postgresql_using="gin"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("document.id", ondelete="CASCADE"))
    ordinal: Mapped[int] = mapped_column(Integer)
    content: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float] | None] = mapped_column(Vector())
    embedding_model: Mapped[str | None] = mapped_column(String(100), index=True)
    tsv: Mapped[str] = mapped_column(TSVECTOR, Computed("to_tsvector('english', content)", persisted=True))
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class UserFact(TimestampsMixin, Base):
    """Long-term memory for agents, e.g. 'prefers low risk', 'buying a house in 2029'."""

    __tablename__ = "user_fact"

    id: Mapped[int] = mapped_column(primary_key=True)
    person_id: Mapped[int | None] = mapped_column(ForeignKey("person.id", ondelete="CASCADE"))
    kind: Mapped[FactKind] = mapped_column(str_enum(FactKind))
    fact: Mapped[str] = mapped_column(Text)
    source: Mapped[FactSource] = mapped_column(str_enum(FactSource))
    confidence: Mapped[Decimal | None] = mapped_column(PERCENT)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AgentRun(Base):
    __tablename__ = "agent_run"
    __table_args__ = (Index("ix_agent_run_agent_started", "agent", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agent: Mapped[str] = mapped_column(String(64))
    trigger: Mapped[AgentTrigger] = mapped_column(str_enum(AgentTrigger))
    status: Mapped[RunStatus] = mapped_column(str_enum(RunStatus), default=RunStatus.RUNNING)
    model: Mapped[str | None] = mapped_column(String(100))
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(100))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Insight(TimestampsMixin, Base):
    """Something an agent wants you to know or do. `data` holds the computed numbers behind it."""

    __tablename__ = "insight"
    __table_args__ = (Index("ix_insight_status_created", "status", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_run.id", ondelete="SET NULL"))
    kind: Mapped[InsightKind] = mapped_column(str_enum(InsightKind))
    severity: Mapped[Severity] = mapped_column(str_enum(Severity), default=Severity.INFO)
    title: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)  # markdown
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[InsightStatus] = mapped_column(str_enum(InsightStatus), default=InsightStatus.NEW)
    feedback_rating: Mapped[int | None] = mapped_column(Integer)  # -1 / +1
    feedback_comment: Mapped[str | None] = mapped_column(Text)
    valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Same alert is not raised twice (e.g. "rebalance:2026-11").
    dedupe_key: Mapped[str | None] = mapped_column(String(128), unique=True)


class Notification(Base):
    __tablename__ = "notification"
    __table_args__ = (Index("ix_notification_status", "status"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    insight_id: Mapped[int | None] = mapped_column(ForeignKey("insight.id", ondelete="CASCADE"))
    channel: Mapped[NotificationChannel] = mapped_column(str_enum(NotificationChannel))
    status: Mapped[DeliveryStatus] = mapped_column(str_enum(DeliveryStatus), default=DeliveryStatus.PENDING)
    error_code: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
