"""Apply the pure round plan to the card/look ledger in one transaction.

Cards are locked in lot-id order before their state is read, so two workers
looking at the same lots serialise instead of both judging the same card.  The
first valid judgment for an inspected count is the only one recorded: the unique
``(lot_id, tested)`` key makes a retried or concurrently resubmitted card a
no-op rather than a second look, so it neither spends risk twice nor changes
the decision.  A retry also re-reads the same open card, so the chain numbers on
the card never change.
"""
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.business.acceptance import AWAIT, frozen_row
from src.business.sequential import RETEST
from src.business.algorithm import plan_lot
from src.business.sampling import draw_for
from src.models.look import Card, Look


def _cards(db, lot_ids):
    rows = db.scalars(
        select(Card).where(Card.lot_id.in_(sorted(lot_ids)))
        .order_by(Card.lot_id, Card.round).with_for_update()
    ).all()
    grouped = {lot_id: [] for lot_id in lot_ids}
    for card in rows:
        grouped[card.lot_id].append(card)
    return grouped


def _latest_looks(db, lot_ids):
    """Latest judgment per lot, newest information first."""
    rows = db.scalars(
        select(Look).where(Look.lot_id.in_(sorted(lot_ids)))
        .order_by(Look.lot_id, Look.tested.desc())
    ).all()
    newest = {}
    for look in rows:
        newest.setdefault(look.lot_id, look)
    return newest


def _record(db, row, run_id):
    """Insert this inspected count's look; False if another run got there first."""
    try:
        with db.begin_nested():
            db.add(Look(lot_id=row["sample_id"], tested=row["tested"],
                        decision=row["decision"], alpha=row["alpha_look"], run_id=run_id))
            db.flush()
    except IntegrityError:
        return False
    return True


def _first_look(db, lot_id):
    """Re-read the stored look after a lost insert race, newest first."""
    return db.scalars(
        select(Look).where(Look.lot_id == lot_id).order_by(Look.tested.desc())
    ).first()


def _close(card, row, run_id):
    card.status = "judged"
    card.decision = row["decision"]
    card.basis = row["reason"]
    card.run_id = run_id


def _issue(db, lot, cards, tested_at_issue, run_id):
    """Open the next card on the currently untested chains."""
    chains = draw_for(lot, sorted(lot.measurements))
    card = Card(lot_id=lot.lot_id, round=1 + len(cards), chains=chains,
                tested_at_issue=tested_at_issue, run_id=run_id)
    db.add(card)
    db.flush()
    cards.append(card)
    return card


def advance(db, pilots, floor, models, run_id):
    """Plan every pilot lot, persist card changes, return ``(rows, cards_in_force)``."""
    lot_ids = [lot.lot_id for lot in pilots]
    grouped = _cards(db, lot_ids)
    latest_entries = {
        lot_id: {"tested": look.tested, "decision": look.decision, "alpha": look.alpha}
        for lot_id, look in _latest_looks(db, lot_ids).items()
    }
    rows, in_force = [], {}
    for lot in sorted(pilots, key=lambda item: item.lot_id):
        cards = grouped[lot.lot_id]
        entry = latest_entries.get(lot.lot_id)
        view = [{"round": card.round, "chains": list(card.chains),
                 "status": card.status, "tested_at_issue": card.tested_at_issue,
                 "decision": card.decision}
                for card in cards]
        plan = plan_lot(lot, floor, models[lot.recipe], entry, view)
        row = plan["row"]
        if plan["record"] and not _record(db, row, run_id):
            # Another run recorded this inspected count first; its judgment is
            # the first valid one and must be the one the batch carries.
            entry = _first_look(db, lot.lot_id)
            row = frozen_row(lot, floor, models[lot.recipe], {
                "tested": entry.tested, "decision": entry.decision, "alpha": entry.alpha,
            })
            plan = {"record": False, "close_round": plan["close_round"],
                    "issue": row["decision"] == RETEST}
        rows.append(row)
        if plan["close_round"] is not None:
            _close(cards[-1], row, run_id)
        if plan["issue"]:
            card = _issue(db, lot, cards, row["tested"], run_id)
            in_force[lot.lot_id] = card.chains
        elif row["decision"] == AWAIT and cards:
            in_force[lot.lot_id] = cards[-1].chains
    return rows, in_force
