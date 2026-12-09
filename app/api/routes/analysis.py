from typing import Annotated
import json
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import (
    endpoint_description,
    error_response,
    json_response_example,
    request_body_example,
)
from app.api.audit_context import audit_context_from_request
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.user import User
from app.schemas.analysis import AnalysisResponse
from app.schemas.examples import ANALYSIS_RESPONSE_EXAMPLE
from app.services.ai_contracts import AIAnalyzer
from app.services.analysis_service import (
    AnalysisInferenceError,
    AnalysisPatientNotFoundError,
    InvalidUploadedImageError,
    UploadedImageTooLargeError,
    analyze_uploaded_image,
)

router = APIRouter(
    prefix="/analysis",
    tags=["analysis"],
)


def get_ai_inference_service(request: Request) -> AIAnalyzer:
    ai_service = getattr(request.app.state, "ai_service", None)
    if ai_service is None:
        raise HTTPException(
            status_code=503,
            detail="AI inference service is not available",
        )
    return ai_service


@router.post(
    "/analyze",
    response_model=AnalysisResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Analyze a medical image",
    description=endpoint_description(
        "Validate and analyze a patient image, then store the resulting prediction.",
        "POST /analysis/analyze as multipart/form-data with patient_id=550e8400-e29b-41d4-a716-446655440000 and image=@scan.png.",
        json.dumps(ANALYSIS_RESPONSE_EXAMPLE, separators=(",", ":")),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — patient is not available to this doctor.",
            "413 Content Too Large — upload exceeds the size limit.",
            "415 Unsupported Media Type — image is malformed, undersized, suspiciously named, executable, ZIP, PDF, or unsupported.",
            "422 Unprocessable Entity — form fields are invalid.",
            "502 Bad Gateway — inference result violates its contract.",
            "503 Service Unavailable — AI inference is not configured.",
        ],
        [
            "201 Created",
            "401 Unauthorized",
            "403 Forbidden",
            "404 Not Found",
            "413 Content Too Large",
            "415 Unsupported Media Type",
            "422 Unprocessable Entity",
            "502 Bad Gateway",
            "503 Service Unavailable",
        ],
    ),
    responses={
        status.HTTP_201_CREATED: json_response_example(
            "Image analyzed and prediction stored",
            "Analysis result",
            ANALYSIS_RESPONSE_EXAMPLE,
        ),
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        status.HTTP_404_NOT_FOUND: error_response(
            "Patient not found",
            "Patient not found",
        ),
        413: error_response(
            "Upload exceeds the size limit",
            "Image exceeds the 25 MB upload limit",
        ),
        status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: error_response(
            "Image is invalid or unsupported",
            "Upload is not a valid PNG or JPEG image",
        ),
        422: error_response(
            "Request validation failed",
            "patient_id and image are required",
        ),
        status.HTTP_502_BAD_GATEWAY: error_response(
            "Inference returned an invalid result",
            "AI inference returned an invalid result",
        ),
        status.HTTP_503_SERVICE_UNAVAILABLE: error_response(
            "Inference service is unavailable",
            "AI inference service is not available",
        ),
    },
    openapi_extra=request_body_example(
        "multipart/form-data",
        "Example image-analysis upload",
        {
            "patient_id": "550e8400-e29b-41d4-a716-446655440000",
            "image": "scan.png",
        },
    ),
)
async def analyze_image_route(
    patient_id: Annotated[
        UUID,
        Form(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ],
    image: Annotated[UploadFile, File(examples=["scan.png"])],
    db: Annotated[AsyncSession, Depends(get_db)],
    ai_service: Annotated[AIAnalyzer, Depends(get_ai_inference_service)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> AnalysisResponse:
    try:
        return await analyze_uploaded_image(
            db,
            ai_service,
            doctor.id,
            patient_id,
            image,
            audit_context=audit_context_from_request(request),
        )
    except AnalysisPatientNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Patient not found") from exc
    except UploadedImageTooLargeError as exc:
        raise HTTPException(
            status_code=413,
            detail="Image exceeds the 25 MB upload limit",
        ) from exc
    except InvalidUploadedImageError as exc:
        raise HTTPException(status_code=415, detail=str(exc)) from exc
    except AnalysisInferenceError as exc:
        raise HTTPException(
            status_code=502,
            detail="AI inference returned an invalid result",
        ) from exc
