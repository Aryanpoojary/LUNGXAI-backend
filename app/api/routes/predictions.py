from datetime import date
import json
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import (
    endpoint_description,
    error_response,
    request_body_example,
)
from app.schemas.examples import (
    EXAMPLE_DISEASE,
    PREDICTION_REQUEST_EXAMPLE,
    PREDICTION_RESPONSE_EXAMPLE,
)
from app.api.audit_context import audit_context_from_request
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.user import User
from app.schemas.prediction import (
    PredictionCreate,
    PredictionListResponse,
    PredictionRead,
    PredictionSource,
    PredictionSortField,
    PredictionSortOrder,
)
from app.services.prediction_service import (
    InvalidPredictionListQueryError,
    PredictionHasReportError,
    PredictionPatientNotFoundError,
    create_prediction,
    delete_prediction,
    get_prediction,
    list_predictions,
)

router = APIRouter(
    prefix="/predictions",
    tags=["prediction history"],
)


@router.post(
    "",
    response_model=PredictionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a prediction record",
    description=endpoint_description(
        "Store a prediction for a patient owned by the authenticated doctor.",
        json.dumps(PREDICTION_REQUEST_EXAMPLE, separators=(",", ":")),
        json.dumps(PREDICTION_RESPONSE_EXAMPLE, separators=(",", ":")),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — patient does not exist or is not owned by this doctor.",
            "422 Unprocessable Entity — request body is invalid.",
        ],
        ["201 Created", "401 Unauthorized", "403 Forbidden", "404 Not Found", "422 Unprocessable Entity"],
    ),
    responses={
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
        422: error_response(
            "Request validation failed",
            "Prediction fields are invalid",
        ),
    },
    openapi_extra=request_body_example(
        "application/json",
        "Example prediction",
        PREDICTION_REQUEST_EXAMPLE,
    ),
)
async def create_prediction_route(
    prediction_data: PredictionCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> PredictionRead:
    try:
        prediction = await create_prediction(
            db,
            doctor.id,
            prediction_data,
            audit_context=audit_context_from_request(request),
        )
    except PredictionPatientNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        ) from exc
    return PredictionRead.model_validate(prediction)


@router.get(
    "",
    response_model=PredictionListResponse,
    summary="List prediction history",
    description=endpoint_description(
        "List predictions for the authenticated doctor's patients with optional filters, pagination, and sorting.",
        f"GET /predictions?patient_id=550e8400-e29b-41d4-a716-446655440000&disease={EXAMPLE_DISEASE}&source=AI&page=1&page_size=20",
        json.dumps(
            {
                "items": [PREDICTION_RESPONSE_EXAMPLE],
                "total": 1,
                "page": 1,
                "page_size": 20,
                "total_pages": 1,
            },
            separators=(",", ":"),
        ),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "422 Unprocessable Entity — filters conflict or query parameters are invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        422: error_response(
            "Invalid filters",
            "min_confidence cannot exceed max_confidence",
        ),
    },
)
async def list_predictions_route(
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    patient_id: Annotated[
        UUID | None,
        Query(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ] = None,
    search: Annotated[
        str | None,
        Query(max_length=100, examples=[EXAMPLE_DISEASE]),
    ] = None,
    disease: Annotated[
        str | None,
        Query(max_length=128, examples=[EXAMPLE_DISEASE]),
    ] = None,
    source: Annotated[PredictionSource | None, Query(examples=["AI"])] = None,
    min_confidence: Annotated[
        float | None,
        Query(ge=0, le=1, allow_inf_nan=False, examples=[0.7]),
    ] = None,
    max_confidence: Annotated[
        float | None,
        Query(ge=0, le=1, allow_inf_nan=False, examples=[0.95]),
    ] = None,
    date_from: Annotated[date | None, Query(examples=["2026-12-01"])] = None,
    date_to: Annotated[date | None, Query(examples=["2026-12-31"])] = None,
    page: Annotated[int, Query(ge=1, examples=[1])] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, examples=[20])] = 20,
    sort_by: Annotated[
        PredictionSortField,
        Query(examples=["created_at"]),
    ] = "created_at",
    sort_order: Annotated[
        PredictionSortOrder,
        Query(examples=["desc"]),
    ] = "desc",
) -> PredictionListResponse:
    try:
        predictions, total, total_pages = await list_predictions(
            db,
            doctor_id=doctor.id,
            patient_id=patient_id,
            page=page,
            page_size=page_size,
            search=search,
            disease=disease,
            source=source,
            min_confidence=min_confidence,
            max_confidence=max_confidence,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except InvalidPredictionListQueryError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return PredictionListResponse(
        items=[PredictionRead.model_validate(item) for item in predictions],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get(
    "/{prediction_id}",
    response_model=PredictionRead,
    summary="Get a prediction",
    description=endpoint_description(
        "Return a prediction owned by the authenticated doctor.",
        "GET /predictions/550e8400-e29b-41d4-a716-446655440001",
        json.dumps(PREDICTION_RESPONSE_EXAMPLE, separators=(",", ":")),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — prediction does not exist or is not owned by this doctor.",
            "422 Unprocessable Entity — prediction UUID is invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "404 Not Found", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        status.HTTP_404_NOT_FOUND: error_response(
            "Prediction not found",
            "Prediction not found",
        ),
        422: error_response(
            "Invalid prediction UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def read_prediction_route(
    prediction_id: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440001"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
) -> PredictionRead:
    prediction = await get_prediction(db, doctor.id, prediction_id)
    if prediction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prediction not found",
        )
    return PredictionRead.model_validate(prediction)


@router.delete(
    "/{prediction_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a prediction",
    description=endpoint_description(
        "Delete a prediction unless it has an associated generated report.",
        "DELETE /predictions/550e8400-e29b-41d4-a716-446655440001",
        "No response body.",
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — prediction does not exist or is not owned by this doctor.",
            "409 Conflict — prediction has generated reports.",
            "422 Unprocessable Entity — prediction UUID is invalid.",
        ],
        ["204 No Content", "401 Unauthorized", "403 Forbidden", "404 Not Found", "409 Conflict", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_204_NO_CONTENT: {"description": "Prediction deleted; no response body."},
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        status.HTTP_404_NOT_FOUND: error_response(
            "Prediction not found",
            "Prediction not found",
        ),
        status.HTTP_409_CONFLICT: error_response(
            "Prediction has generated reports",
            "Prediction has generated reports and cannot be deleted",
        ),
        422: error_response(
            "Invalid prediction UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def delete_prediction_route(
    prediction_id: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440001"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
) -> Response:
    try:
        deleted = await delete_prediction(db, doctor.id, prediction_id)
    except PredictionHasReportError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Prediction has generated reports and cannot be deleted",
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prediction not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
