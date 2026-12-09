"""Results endpoints."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import ResultsResponse
from app.services.experiment_engine import experiment_engine

router = APIRouter()


@router.get("/api/sessions/{session_id}/results", response_model=ResultsResponse)
def get_results(session_id: UUID, db: Session = Depends(get_db)) -> ResultsResponse:
    return ResultsResponse(**experiment_engine.get_results(db, session_id))
