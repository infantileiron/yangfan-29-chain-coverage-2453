from datetime import datetime

from sqlalchemy import JSON, Float, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.models.base import Base, new_id, utcnow


class Look(Base):
    """First valid judgment recorded for one lot at one inspected count.

    The ledger makes the sequential risk cumulative across runs: a later look
    may only spend the risk between its own information fraction and the
    latest earlier look.  The unique key keeps a retried or concurrently
    resubmitted card from spending the same risk twice.
    """

    __tablename__ = "looks"
    __table_args__ = (UniqueConstraint("lot_id", "tested", name="one_look_per_lot_and_size"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    lot_id: Mapped[str] = mapped_column(String(120), index=True)
    tested: Mapped[int]
    decision: Mapped[str] = mapped_column(String(20))
    alpha: Mapped[float] = mapped_column(Float, default=0.0)
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Card(Base):
    """A physical blind draw card issued for a lot.

    ``chains`` is the fixed draw.  A card stays open until every listed chain
    has a measurement; only then is the round judged.  Re-issuing after an
    interruption reads the same row, so the chain numbers never change.
    """

    __tablename__ = "cards"
    __table_args__ = (UniqueConstraint("lot_id", "round", name="one_card_per_lot_and_round"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    lot_id: Mapped[str] = mapped_column(String(120), index=True)
    round: Mapped[int]
    chains: Mapped[list] = mapped_column(JSON)
    tested_at_issue: Mapped[int]
    status: Mapped[str] = mapped_column(String(20), default="open")
    decision: Mapped[str | None] = mapped_column(String(20))
    basis: Mapped[str | None] = mapped_column(String(500))
    run_id: Mapped[str | None] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
