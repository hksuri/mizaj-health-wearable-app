from __future__ import annotations

from fastapi import APIRouter, HTTPException

from mizaj.agent.tools import latest_home_metrics
from mizaj.data.duckdb import connect_gold

router = APIRouter(prefix="/api")


@router.get("/metrics/latest")
def metrics_latest() -> dict[str, object]:
    try:
        gold = connect_gold()
    except FileNotFoundError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    try:
        return latest_home_metrics(gold)
    finally:
        gold.close()
