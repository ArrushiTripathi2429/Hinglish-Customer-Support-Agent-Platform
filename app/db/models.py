from datetime import date, datetime, timezone

from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Order(Base):
    __tablename__ = "orders"
    order_id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str] = mapped_column(index=True)
    item: Mapped[str]
    total_amount_inr: Mapped[int]
    status: Mapped[str]  # processing | shipped | delivered
    expected_delivery: Mapped[date]
    delivered_on: Mapped[date | None]
    carrier: Mapped[str | None]
    last_scan: Mapped[str | None]


class RefundRecord(Base):
    __tablename__ = "refunds"
    idempotency_key: Mapped[str] = mapped_column(primary_key=True)
    order_id: Mapped[str] = mapped_column(index=True)
    customer_id: Mapped[str]
    amount_inr: Mapped[int]
    reason: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=_now)


class Ticket(Base):
    __tablename__ = "tickets"
    ticket_id: Mapped[str] = mapped_column(primary_key=True)
    customer_id: Mapped[str] = mapped_column(index=True)
    category: Mapped[str]
    severity: Mapped[str]
    summary: Mapped[str]
    order_id: Mapped[str | None]
    status: Mapped[str] = mapped_column(default="open")
    dedupe_key: Mapped[str] = mapped_column(unique=True)
    created_at: Mapped[datetime] = mapped_column(default=_now)