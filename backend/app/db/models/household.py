from datetime import date
from typing import Any

from sqlalchemy import Date, Index, String, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampsMixin, str_enum
from app.db.enums import InstitutionKind, Relation, RiskProfile


class Person(TimestampsMixin, Base):
    """A household member. PAN itself is never stored."""

    __tablename__ = "person"
    __table_args__ = (
        Index("uq_person_primary", "is_primary", unique=True, postgresql_where=text("is_primary")),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    relation: Mapped[Relation] = mapped_column(str_enum(Relation))
    is_primary: Mapped[bool] = mapped_column(default=False)
    date_of_birth: Mapped[date | None] = mapped_column(Date)
    # HMAC of the PAN: lets us match CAS folios to a person without storing the PAN.
    pan_hmac: Mapped[str | None] = mapped_column(String(64), unique=True)
    pan_last4: Mapped[str | None] = mapped_column(String(4))
    risk_profile: Mapped[RiskProfile | None] = mapped_column(str_enum(RiskProfile))


class Institution(TimestampsMixin, Base):
    __tablename__ = "institution"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    kind: Mapped[InstitutionKind] = mapped_column(str_enum(InstitutionKind))
    website: Mapped[str | None] = mapped_column(String(200))


class AppSetting(TimestampsMixin, Base):
    """Household-level settings (tax regime, emergency-fund months, alert preferences...)."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)
