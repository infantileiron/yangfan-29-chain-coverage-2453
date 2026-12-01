from fastapi import APIRouter, HTTPException

from src.config.settings import Session
from src.constants.workflow import Decision, Stage
from src.services.reviews import lookup
from src.services.runs import require

from .acceptance import CANDIDATE

router = APIRouter()


@router.get("/domain/chain-inspection/{run_id}", summary="读取润滑工艺分布、试润批与盲样卡")
def inspection_packet(run_id: str):
    with Session() as db:
        run = require(db, run_id)
        if run.status != Stage.SUCCEEDED.value or run.result is None:
            raise HTTPException(409, "计算成功后才能读取链条抽验卡。")
        result = run.result
        review = lookup(db, run_id)
        signed = set(review.samples) if review and review.decision == Decision.APPROVE.value else set()
        cards = []
        for card in result["inspection_cards"]:
            eligible = card["decision"] == CANDIDATE
            cards.append({**card, "releasable": eligible and card["sample_id"] in signed})
        return {
            "run_id": run.id,
            "floor": result["density_floor"],
            "rows": result["rows"],
            "density_by_recipe": result["density_by_recipe"],
            "inspection_cards": cards,
            "sequential": result.get("sequential"),
        }
