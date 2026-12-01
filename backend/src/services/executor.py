import json
import logging
import math
from datetime import timedelta

from sqlalchemy import and_, or_, select, update

from src.business.algorithm import assemble
from src.business.density import fit_density
from src.business.observations import read_lots
from src.business.profile import PROFILE
from src.config.settings import ARTIFACTS, Session
from src.constants.workflow import Stage
from src.models.base import new_id, utcnow
from src.models.dataset import Dataset
from src.models.run import Run
from src.services import looks
from src.services.audit import record
from src.services.exports import result_keys
from src.utils.csv_data import render_csv

log = logging.getLogger(__name__)
LEASE = timedelta(minutes=10)
MAX_ATTEMPTS = 3


def claim():
    expired = utcnow() - LEASE
    stale = and_(Run.status == Stage.RUNNING.value, Run.started_at < expired)
    available = or_(Run.status == Stage.QUEUED.value, stale)
    with Session.begin() as db:
        exhausted = db.scalars(select(Run).where(stale, Run.attempts >= MAX_ATTEMPTS).with_for_update(skip_locked=True))
        for run in exhausted:
            run.status = Stage.FAILED.value
            run.error = "后台任务多次中断。请提交新的计算单。"
            run.finished_at = utcnow()
            record(db, "worker", "run_failed", run.id)
        run = db.scalar(
            select(Run).where(available, Run.attempts < MAX_ATTEMPTS)
            .order_by(Run.created_at, Run.id).limit(1).with_for_update(skip_locked=True)
        )
        if run is None:
            return None
        run.status = Stage.RUNNING.value
        run.lease = new_id()
        run.started_at = utcnow()
        run.attempts += 1
        dataset = db.get(Dataset, run.dataset_id)
        return run.id, run.lease, run.parameter, dataset.rows


def verify_result(result):
    if not result["rows"]:
        raise ValueError("当前参数没有得到可交接的结果。请检查数据并调整参数。")
    samples = set()
    chart = PROFILE["chart"]["key"]
    for row in result["rows"]:
        if not set(result_keys()).issubset(row) or row["sample_id"] in samples:
            raise ValueError("算法结果包含重复样本或缺少导出列。")
        if not isinstance(row[chart], (float, int)) or not math.isfinite(row[chart]):
            raise ValueError("算法结果包含无效的图表数值。")
        samples.add(row["sample_id"])
    json.dumps(result, ensure_ascii=False, allow_nan=False)
    return result


def compute(db, rows, parameter, run_id):
    """Run the round plan and card ledger inside the caller's transaction."""
    reference, pilots = read_lots(rows)
    models = {recipe: fit_density(reference[recipe], recipe)
              for recipe in sorted({lot.recipe for lot in pilots})}
    decisions, chains = looks.advance(db, pilots, parameter, models, run_id)
    density = [models[recipe].report(recipe, parameter, len(reference[recipe]))
               for recipe in sorted(models)]
    previous = {row["sample_id"]: row["previous_tested"] for row in decisions}
    by_id = {lot.lot_id: lot for lot in pilots}
    return assemble(decisions, by_id, chains, density, parameter, previous)


class LeaseLost(Exception):
    """The run was reclaimed by another worker before this one finished."""


def execute(job):
    run_id, lease, parameter, rows = job
    artifact = None
    error = None
    try:
        with Session.begin() as db:
            # Card ledger and run result commit together: a run that loses its
            # lease, fails verification, or cannot write the artifact leaves no
            # judged look or issued card behind, so a retry repeats the same
            # round instead of spending the sequential risk twice.
            result = verify_result(compute(db, rows, parameter, run_id))
            artifact = f"{run_id}-{lease}.csv"
            path = ARTIFACTS / artifact
            temporary = path.with_suffix(".tmp")
            temporary.write_text("﻿" + render_csv(result["rows"], result_keys(), protect=True), encoding="utf-8")
            temporary.replace(path)
            change = db.execute(update(Run).where(
                Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value,
            ).values(status=Stage.SUCCEEDED.value, result=result, artifact=artifact,
                     error=None, finished_at=utcnow()))
            if not change.rowcount:
                raise LeaseLost()
            record(db, "worker", f"run_{Stage.SUCCEEDED.value}", run_id)
    except LeaseLost:
        # Another worker owns the run now; its transaction is the authoritative
        # one.  Drop our artifact and change nothing else.
        if artifact:
            (ARTIFACTS / artifact).unlink(missing_ok=True)
        return
    except ValueError as exc:
        error, artifact = str(exc), None
    except Exception:
        log.exception("Run %s failed", run_id)
        error, artifact = "计算或导出失败。请检查输入并重新提交。", None
    if error:
        with Session.begin() as db:
            change = db.execute(update(Run).where(
                Run.id == run_id, Run.lease == lease, Run.status == Stage.RUNNING.value,
            ).values(status=Stage.FAILED.value, result=None, artifact=None,
                     error=error, finished_at=utcnow()))
            if change.rowcount:
                record(db, "worker", f"run_{Stage.FAILED.value}", run_id)
