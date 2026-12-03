from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session as DBSession

from app.database.connection import get_db
from app.database.models import Assessment, EmissionSource, Session as ConversationSession
from app.models.schemas import (
    AssessmentCompleteRequest,
    AssessmentCompleteResponse,
    EmissionSourceResponse,
)


router = APIRouter(prefix="/assessment", tags=["assessment"])


def _to_response(assessment: Assessment) -> AssessmentCompleteResponse:
    result: Dict[str, Any] = assessment.result or {}
    sources: List[EmissionSourceResponse] = []
    for source in sorted(assessment.emission_sources, key=lambda item: item.id):
        iso_value = source.iso_category or (source.category if source.category != "待確認" else None)
        sources.append(
            EmissionSourceResponse(
                id=source.id,
                assessment_id=source.assessment_id,
                name=source.name,
                category=iso_value,
                iso_category=source.iso_category,
                iso_reasoning=source.iso_reasoning,
                iso_confidence=source.iso_confidence,
                ghg_scope=source.ghg_scope,
                ghg_scope3_category=source.ghg_scope3_category,
                ghg_reasoning=source.ghg_reasoning,
                ghg_confidence=source.ghg_confidence,
                description=source.description,
                reasoning=source.reasoning,
                confidence=source.confidence,
                activity_data=source.activity_data,
                pending_items=source.pending_items or [],
                evidence=source.evidence,
                created_at=source.created_at,
            )
        )
    return AssessmentCompleteResponse(
        id=assessment.id,
        session_id=assessment.session_id,
        status=assessment.status,
        organization_name=result.get("organization_name"),
        organizational_boundary=result.get("organizational_boundary"),
        operational_control=result.get("operational_control"),
        created_at=assessment.created_at,
        updated_at=assessment.updated_at,
        emission_sources=sources,
    )


@router.post(
    "/complete",
    response_model=AssessmentCompleteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="完成盤查並保存雙標準分類結果",
)
def complete_assessment(
    request: AssessmentCompleteRequest,
    db: DBSession = Depends(get_db),
) -> AssessmentCompleteResponse:
    session = db.get(ConversationSession, request.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="找不到指定的 Session。")
    if session.assessment is not None:
        raise HTTPException(status_code=409, detail="此 Session 已建立盤查結果。")

    assessment = Assessment(
        session_id=session.id,
        status="completed",
        result={
            "organization_name": request.organization_name,
            "organizational_boundary": request.organizational_boundary,
            "operational_control": request.operational_control,
        },
    )
    for source in request.sources:
        assessment.emission_sources.append(
            EmissionSource(
                name=source.name,
                category=source.iso_category.value if source.iso_category else "待確認",
                iso_category=source.iso_category.value if source.iso_category else None,
                iso_reasoning=source.iso_reasoning,
                iso_confidence=source.iso_confidence,
                ghg_scope=source.ghg_scope.value if source.ghg_scope else None,
                ghg_scope3_category=(
                    source.ghg_scope3_category.value
                    if source.ghg_scope3_category
                    else None
                ),
                ghg_reasoning=source.ghg_reasoning,
                ghg_confidence=source.ghg_confidence,
                description=source.description,
                activity_data=source.activity_data,
                pending_items=source.pending_items,
                evidence=source.evidence,
                display_result=(
                    source.display_result.model_dump(mode="json")
                    if source.display_result
                    else None
                ),
                verification_record=(
                    source.verification_record.model_dump(mode="json")
                    if source.verification_record
                    else None
                ),
            )
        )
    try:
        db.add(assessment)
        db.commit()
        db.refresh(assessment)
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="此 Session 已建立盤查結果。") from exc
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(status_code=500, detail="資料庫操作失敗。") from exc
    return _to_response(assessment)


@router.get(
    "/{assessment_id}",
    response_model=AssessmentCompleteResponse,
    summary="查詢完整盤查結果",
)
def get_assessment(
    assessment_id: int,
    db: DBSession = Depends(get_db),
) -> AssessmentCompleteResponse:
    assessment = db.get(Assessment, assessment_id)
    if assessment is None:
        raise HTTPException(status_code=404, detail="找不到指定的 Assessment。")
    return _to_response(assessment)
