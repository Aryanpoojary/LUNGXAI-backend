import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_doctor
from app.config import get_model_config
from app.database.session import get_db
from app.models.prediction import Prediction
from app.models.user import User
from app.utils.disease_labels import DISEASE_INDEX
from app.schemas.analysis import DenseNetAnalyzeResponse, GradcamResponse, ModelInfoResponse
from app.services.gradcam import generate_gradcam
from app.services.model_loader import DenseNetModelBundle, get_densenet_bundle
from app.services.prediction import run_prediction
from app.services.preprocessing import preprocess_image

router = APIRouter(prefix="/api", tags=["densenet"])


def _require_bundle(request: Request) -> DenseNetModelBundle:
    bundle = getattr(request.app.state, "densenet_bundle", None) or get_densenet_bundle()
    if bundle is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="DenseNet-121 model is not loaded",
        )
    return bundle


@router.post("/analyze", response_model=DenseNetAnalyzeResponse)
async def analyze_xray(
    request: Request,
    file: Annotated[UploadFile, File(...)],
) -> DenseNetAnalyzeResponse:
    bundle = _require_bundle(request)
    cfg = get_model_config()
    image_bytes = await file.read()
    preprocessed, _ = preprocess_image(image_bytes, img_size=int(cfg["img_size"]))
    return run_prediction(bundle, preprocessed)


@router.post("/gradcam", response_model=GradcamResponse)
async def gradcam_xray(
    request: Request,
    file: Annotated[UploadFile, File(...)],
    target_index: Annotated[int | None, Query(ge=0, lt=15)] = None,
) -> GradcamResponse:
    bundle = _require_bundle(request)
    cfg = get_model_config()
    image_bytes = await file.read()
    preprocessed, original_rgb = preprocess_image(image_bytes, img_size=int(cfg["img_size"]))
    return generate_gradcam(bundle, preprocessed, original_rgb, target_index=target_index)


@router.get("/model-info", response_model=ModelInfoResponse)
async def model_info(request: Request) -> ModelInfoResponse:
    cfg = get_model_config()
    bundle = getattr(request.app.state, "densenet_bundle", None) or get_densenet_bundle()
    return ModelInfoResponse(
        img_size=int(cfg["img_size"]),
        num_classes=int(cfg["num_classes"]),
        class_names=list(cfg["class_names"]),
        best_thresholds=[float(t) for t in cfg["best_thresholds"]],
        mean_test_macro_roc_auc=float(cfg["mean_test_macro_roc_auc"]),
        model_loaded=bundle is not None,
    )


class SavePredictionRequest(BaseModel):
    patient_id: UUID
    predicted_disease: str
    class_index: int
    confidence: float
    uncertainty: float
    probabilities: dict[str, float]
    gradcam_path: str
    image_data: str | None = None
    gradcam_data: str | None = None
    inference_time_ms: float | None = None


@router.post("/predictions", status_code=status.HTTP_201_CREATED)
async def save_densenet_prediction(
    payload: SavePredictionRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _doctor: Annotated[User, Depends(get_current_doctor)],
) -> dict[str, str]:
    normalized_disease = payload.predicted_disease.replace("_", " ")
    normalized_probs = {k.replace("_", " "): v for k, v in payload.probabilities.items()}
    class_index = DISEASE_INDEX.get(normalized_disease, payload.class_index)
    pred = Prediction(
        patient_id=payload.patient_id,
        predicted_disease=normalized_disease,
        class_index=class_index,
        confidence=payload.confidence,
        uncertainty=payload.uncertainty,
        probabilities=normalized_probs,
        gradcam_path=payload.gradcam_path,
        image_path=payload.gradcam_path,
        image_data=payload.image_data,
        gradcam_data=payload.gradcam_data,
        source="AI",
        ai_model_version="densenet121_v1",
        inference_time_ms=payload.inference_time_ms,
    )
    db.add(pred)
    await db.commit()
    await db.refresh(pred)
    return {"id": str(pred.prediction_id)}


class ReviewPredictionRequest(BaseModel):
    reviewer: str
    corrected_label: str | None = None


@router.post("/predictions/{prediction_id}/review")
async def review_prediction(
    prediction_id: UUID,
    payload: ReviewPredictionRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
    _doctor: Annotated[User, Depends(get_current_doctor)],
) -> dict[str, str]:
    pred = await db.get(Prediction, prediction_id)
    if pred is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prediction not found")
    if payload.corrected_label:
        normalized = payload.corrected_label.replace("_", " ")
        pred.predicted_disease = normalized
        pred.class_index = DISEASE_INDEX.get(normalized, pred.class_index)
    pred.source = "Manual"
    await db.commit()
    return {"id": str(pred.prediction_id), "status": "Completed", "reviewed_by": payload.reviewer}
