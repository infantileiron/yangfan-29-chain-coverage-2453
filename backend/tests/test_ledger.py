"""Card ledger behaviour against a real (SQLite) database."""
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.business.algorithm import assemble  # noqa: E402
from src.business.demo import demo_rows, image  # noqa: E402
from src.business.density import fit_density  # noqa: E402
from src.business.observations import read_lots  # noqa: E402
from src.business.profile import PROFILE  # noqa: E402
from src.business.sequential import CANDIDATE, HOLD, RETEST, SIDE_RISK  # noqa: E402
from src.config.settings import Session, engine  # noqa: E402
from migrations.bootstrap import SCHEMA  # noqa: E402
from src.models.base import Base  # noqa: E402
from src.models.look import Card, Look  # noqa: E402
from src.services import looks  # noqa: E402
from src.utils.csv_data import parse_csv, render_csv  # noqa: E402

COLUMNS = [column["key"] for column in PROFILE["columns"]]
Base.metadata.create_all(engine, tables=[model.__table__ for model in SCHEMA])


@pytest.fixture()
def rows():
    return parse_csv(render_csv(demo_rows(), COLUMNS), PROFILE["columns"])


@pytest.fixture(autouse=True)
def clean_tables():
    with Session.begin() as db:
        for model in (Look, Card):
            db.query(model).delete()
    yield
    with Session.begin() as db:
        for model in (Look, Card):
            db.query(model).delete()


def run(rows, run_id):
    reference, pilots = read_lots(rows)
    models = {recipe: fit_density(reference[recipe], recipe) for recipe in reference}
    with Session.begin() as db:
        decisions, chains = looks.advance(db, pilots, 0.9, models, run_id)
    density = [models[recipe].report(recipe, 0.9, len(reference[recipe])) for recipe in sorted(models)]
    previous = {row["sample_id"]: row["previous_tested"] for row in decisions}
    return assemble(decisions, {lot.lot_id: lot for lot in pilots}, chains, density, 0.9, previous)


def by_id(result):
    return {row["sample_id"]: row for row in result["rows"]}


def cards(lot_id):
    with Session() as db:
        return db.scalars(select(Card).where(Card.lot_id == lot_id).order_by(Card.round)).all()


def looks_for(lot_id):
    with Session() as db:
        return db.scalars(select(Look).where(Look.lot_id == lot_id).order_by(Look.tested)).all()


def test_first_round_issues_cards_for_retest_lots(rows):
    result = run(rows, "run-1")
    first = by_id(result)
    assert first["TL-PW01"]["decision"] == CANDIDATE
    assert first["TL-PO02"]["decision"] == HOLD
    assert first["TL-PO03"]["decision"] == RETEST
    assert first["TL-PW04"]["decision"] == HOLD
    issued = cards("TL-PO03")
    assert len(issued) == 1 and issued[0].status == "open"
    tested = {r["chain_no"] for r in demo_rows() if r["lot_id"] == "TL-PO03"}
    assert not set(issued[0].chains) & tested
    assert cards("TL-PW01") == []


def test_retry_issues_no_duplicate_and_spends_nothing(rows):
    run(rows, "run-1")
    before = {lot: [look.tested for look in looks_for(lot)] for lot in ("TL-PO03", "TL-PW01")}
    retry = run(rows, "run-1b")
    assert len(cards("TL-PO03")) == 1
    assert {lot: [look.tested for look in looks_for(lot)] for lot in before} == before
    # Repeated looks are frozen or waiting; no risk is spent twice.
    for row in retry["rows"]:
        assert row["alpha_look"] == 0.0


def test_partial_card_waits_then_completes(rows):
    run(rows, "run-1")
    card = cards("TL-PO03")[0]
    partial = [number for number in card.chains[:6]
               if not any(r["lot_id"] == "TL-PO03" and r["chain_no"] == number for r in rows)]
    for number in partial:
        rows.append(image("TL-PO03", "试润", "油基滴注", 80, number, 985))
    waiting = by_id(run(rows, "run-2"))["TL-PO03"]
    assert waiting["decision"] == "待收卡"
    assert waiting["tested"] == 24 + len(partial)
    rest = [number for number in card.chains
            if not any(r["lot_id"] == "TL-PO03" and r["chain_no"] == number for r in rows)]
    for number in rest:
        rows.append(image("TL-PO03", "试润", "油基滴注", 80, number, 985))
    completed = by_id(run(rows, "run-3"))["TL-PO03"]
    assert completed["tested"] == 24 + len(card.chains)
    assert completed["alpha_look"] > 0
    assert len(cards("TL-PO03")) == 2 and cards("TL-PO03")[0].status == "judged"


def test_blind_cards_never_repeat_chains(rows):
    run(rows, "run-1")
    first = cards("TL-PO03")[0]
    for number in first.chains:
        if not any(r["lot_id"] == "TL-PO03" and r["chain_no"] == number for r in rows):
            rows.append(image("TL-PO03", "试润", "油基滴注", 80, number, 985))
    run(rows, "run-2")
    second = cards("TL-PO03")[1]
    assert not set(first.chains) & set(second.chains)
    tested = {r["chain_no"] for r in rows if r["lot_id"] == "TL-PO03"}
    assert not set(second.chains) & tested


def test_look_alpha_sums_within_budget(rows):
    run(rows, "run-1")
    card = cards("TL-PO03")[0]
    for number in card.chains:
        if not any(r["lot_id"] == "TL-PO03" and r["chain_no"] == number for r in rows):
            rows.append(image("TL-PO03", "试润", "油基滴注", 80, number, 990))
    run(rows, "run-2")
    spent = sum(look.alpha for look in looks_for("TL-PO03"))
    assert spent <= SIDE_RISK + 1e-9


def test_final_lot_is_not_reopened(rows):
    run(rows, "run-1")
    # A late extra photo on a released lot must not flip its decision.
    rows.append(image("TL-PW01", "试润", "蜡基点涂", 80, 41, 0))
    again = by_id(run(rows, "run-2"))["TL-PW01"]
    assert again["decision"] == CANDIDATE
    assert again["frozen"] is True


def test_duplicate_chain_keeps_first_reading(rows):
    original = next(r for r in rows if r["lot_id"] == "TL-PO03" and r["chain_no"] == 1)
    duplicate = dict(original, sample_id="TL-PO03-RETRY", lubed_pixels=0)
    rows.append(duplicate)
    result = by_id(run(rows, "run-1"))["TL-PO03"]
    assert result["tested"] == 24
    assert result["zero"] == 0

    # Reverse order: a bad first copy followed by a good retry keeps the first.
    bad_first = image("TL-PO03", "试润", "油基滴注", 80, 77, 0)
    bad_first["sample_id"] = "TL-PO03-BAD"
    retry = image("TL-PO03", "试润", "油基滴注", 80, 77, 990)
    retry["sample_id"] = "TL-PO03-RETRY-B"
    rows.extend([bad_first, retry])
    again = by_id(run(rows, "run-2"))["TL-PO03"]
    assert again["tested"] == 25
    assert again["zero"] == 1


def test_failed_run_leaves_no_look(rows, tmp_path, monkeypatch):
    """A run that cannot write its artifact must not spend the round's risk."""
    from src.services import executor
    from src.models.base import Base
    from src.models.dataset import Dataset
    from src.models.run import Run
    from src.models.account import Account
    from src.models.audit import Event
    from src.models.review import Review

    Base.metadata.create_all(engine, tables=[m.__table__ for m in (Account, Dataset, Run, Review, Event)])
    with Session.begin() as db:
        db.query(Run).delete()
        db.query(Dataset).delete()
        item = Dataset(name="t", checksum="c" * 64, rows=rows, author="t")
        db.add(item)
        db.flush()
        run_id = f"run-{item.id}"
        db.add(Run(id=run_id, dataset_id=item.id, label="t", parameter=0.9,
                   actor="t", status="running", lease="lease", attempts=1))
    monkeypatch.setattr(executor, "ARTIFACTS", tmp_path / "missing")
    executor.execute((run_id, "lease", 0.9, rows))
    with Session() as db:
        assert db.get(Run, run_id).status == "failed"
        assert db.query(Look).count() == 0
        assert db.query(Card).count() == 0
    # Retry with a writable artifacts directory judges the round exactly once.
    monkeypatch.setattr(executor, "ARTIFACTS", tmp_path)
    with Session.begin() as db:
        run = db.get(Run, run_id)
        run.status = "running"
        run.lease = "lease2"
    executor.execute((run_id, "lease2", 0.9, rows))
    with Session() as db:
        assert db.get(Run, run_id).status == "succeeded"
    with Session() as db:
        assert [look.tested for look in db.scalars(select(Look).where(Look.lot_id == "TL-PO03"))] == [24]
        assert db.query(Card).count() == 1


def test_lost_card_is_reissued_identically(rows):
    """An interrupted transaction must re-issue the same blind card, not a new draw."""
    run(rows, "run-1")
    original = list(cards("TL-PO03")[0].chains)
    with Session.begin() as db:
        for card in db.query(Card).filter(Card.lot_id == "TL-PO03"):
            db.delete(card)
    waiting = by_id(run(rows, "run-2"))["TL-PO03"]
    assert waiting["decision"] == "待收卡"
    reissued = cards("TL-PO03")
    assert len(reissued) == 1 and list(reissued[0].chains) == original
