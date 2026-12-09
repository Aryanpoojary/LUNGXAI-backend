from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import (
    endpoint_description,
    error_response,
    request_body_example,
)
from app.api.audit_context import audit_context_from_request
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.user import User
from app.schemas.patient import (
    PatientCreate,
    PatientGender,
    PatientListResponse,
    PatientRead,
    PatientSortField,
    PatientSortOrder,
    PatientUpdate,
)
from app.services.patient_service import (
    InvalidPatientListQueryError,
    PatientHasPredictionHistoryError,
    PatientIdentifierAlreadyExistsError,
    create_patient,
    delete_patient,
    get_patient,
    list_patients,
    update_patient,
)

router = APIRouter(
    prefix="/patients",
    tags=["patients"],
)


@router.post(
    "",
    response_model=PatientRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create a patient",
    description=endpoint_description(
        "Create a patient record owned by the authenticated doctor.",
        '{"patient_id":"P-10042","name":"Alex Morgan","age":52,"gender":"Other","phone":"+1 555 010 2040","email":"alex.morgan@example.com","address":"100 Example Street"}',
        '{"id":"550e8400-e29b-41d4-a716-446655440000","patient_id":"P-10042","name":"Alex Morgan","age":52,"gender":"Other","phone":"+1 555 010 2040","email":"alex.morgan@example.com","address":"100 Example Street","created_at":"2026-12-01T10:00:00Z","updated_at":"2026-12-01T10:00:00Z"}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "409 Conflict — patient ID already exists for this doctor.",
            "422 Unprocessable Entity — request body is invalid.",
        ],
        ["201 Created", "401 Unauthorized", "403 Forbidden", "409 Conflict", "422 Unprocessable Entity"],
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
        status.HTTP_409_CONFLICT: error_response(
            "Patient ID already exists",
            "A patient with this patient ID already exists for your account",
        ),
        422: error_response(
            "Request validation failed",
            "Patient fields are invalid",
        ),
    },
    openapi_extra=request_body_example(
        "application/json",
        "Example patient",
        {
            "patient_id": "P-10042",
            "name": "Alex Morgan",
            "age": 52,
            "gender": "Other",
            "phone": "+1 555 010 2040",
            "email": "alex.morgan@example.com",
            "address": "100 Example Street",
        },
    ),
)
async def create_patient_route(
    patient_data: PatientCreate,
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> PatientRead:
    try:
        patient = await create_patient(
            db,
            doctor.id,
            patient_data,
            audit_context=audit_context_from_request(request),
        )
    except PatientIdentifierAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A patient with this patient ID already exists for your account",
        ) from exc
    return PatientRead.model_validate(patient)


@router.get(
    "",
    response_model=PatientListResponse,
    summary="List patients",
    description=endpoint_description(
        "List the authenticated doctor's patients with optional filters, pagination, and sorting.",
        "GET /patients?search=Alex&gender=Female&date_from=2026-01-01&date_to=2026-12-31&page=1&page_size=20&sort_by=name&sort_order=asc",
        '{"items":[{"id":"550e8400-e29b-41d4-a716-446655440000","patient_id":"P-10042","name":"Alex Morgan","age":52,"gender":"Other","phone":"+1 555 010 2040","email":"alex.morgan@example.com","address":"100 Example Street","created_at":"2026-12-01T10:00:00Z","updated_at":"2026-12-01T10:00:00Z"}],"total":1,"page":1,"page_size":20,"total_pages":1}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "422 Unprocessable Entity — query parameters conflict or are invalid.",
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
            "age cannot be combined with min_age or max_age",
        ),
    },
)
async def list_patients_route(
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    search: Annotated[str | None, Query(max_length=100, examples=["Alex"])] = None,
    name: Annotated[str | None, Query(max_length=255, examples=["Alex Morgan"])] = None,
    patient_id: Annotated[str | None, Query(max_length=64, examples=["P-10042"])] = None,
    gender: Annotated[PatientGender | None, Query(examples=["Other"])] = None,
    age: Annotated[int | None, Query(ge=0, le=130, examples=[52])] = None,
    min_age: Annotated[int | None, Query(ge=0, le=130, examples=[18])] = None,
    max_age: Annotated[int | None, Query(ge=0, le=130, examples=[65])] = None,
    date_from: Annotated[date | None, Query(examples=["2026-01-01"])] = None,
    date_to: Annotated[date | None, Query(examples=["2026-12-31"])] = None,
    page: Annotated[int, Query(ge=1, examples=[1])] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, examples=[20])] = 20,
    sort_by: Annotated[PatientSortField, Query(examples=["name"])] = "created_at",
    sort_order: Annotated[PatientSortOrder, Query(examples=["asc"])] = "desc",
) -> PatientListResponse:
    try:
        patients, total, total_pages = await list_patients(
            db,
            doctor_id=doctor.id,
            search=search,
            page=page,
            page_size=page_size,
            name=name,
            patient_id=patient_id,
            gender=gender,
            age=age,
            min_age=min_age,
            max_age=max_age,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except InvalidPatientListQueryError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return PatientListResponse(
        items=[PatientRead.model_validate(patient) for patient in patients],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get(
    "/{patient_uuid}",
    response_model=PatientRead,
    summary="Get a patient",
    description=endpoint_description(
        "Return a patient owned by the authenticated doctor.",
        "GET /patients/550e8400-e29b-41d4-a716-446655440000",
        '{"id":"550e8400-e29b-41d4-a716-446655440000","patient_id":"P-10042","name":"Alex Morgan","age":52,"gender":"Other","phone":"+1 555 010 2040","email":"alex.morgan@example.com","address":"100 Example Street","created_at":"2026-12-01T10:00:00Z","updated_at":"2026-12-01T10:00:00Z"}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — patient does not exist or is not owned by this doctor.",
            "422 Unprocessable Entity — patient UUID is invalid.",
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
            "Patient not found",
            "Patient not found",
        ),
        422: error_response(
            "Invalid patient UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def read_patient_route(
    patient_uuid: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
) -> PatientRead:
    patient = await get_patient(db, doctor.id, patient_uuid)
    if patient is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        )
    return PatientRead.model_validate(patient)


@router.patch(
    "/{patient_uuid}",
    response_model=PatientRead,
    summary="Update a patient",
    description=endpoint_description(
        "Update one or more fields of a patient owned by the authenticated doctor.",
        'PATCH /patients/550e8400-e29b-41d4-a716-446655440000 with {"age":53,"phone":"+1 555 010 2040"}',
        '{"id":"550e8400-e29b-41d4-a716-446655440000","patient_id":"P-10042","name":"Alex Morgan","age":53,"gender":"Other","phone":"+1 555 010 2040","email":"alex.morgan@example.com","address":"100 Example Street","created_at":"2026-12-01T10:00:00Z","updated_at":"2026-12-04T10:00:00Z"}',
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — patient does not exist or is not owned by this doctor.",
            "409 Conflict — patient ID already exists for this doctor.",
            "422 Unprocessable Entity — request body or UUID is invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "404 Not Found", "409 Conflict", "422 Unprocessable Entity"],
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
        status.HTTP_409_CONFLICT: error_response(
            "Patient ID already exists",
            "A patient with this patient ID already exists for your account",
        ),
        422: error_response(
            "Request validation failed",
            "Patient fields are invalid",
        ),
    },
    openapi_extra=request_body_example(
        "application/json",
        "Example patient update",
        {"age": 53, "phone": "+1 555 010 2040"},
    ),
)
async def update_patient_route(
    patient_uuid: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ],
    patient_data: PatientUpdate,
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> PatientRead:
    try:
        updated_patient = await update_patient(
            db,
            doctor.id,
            patient_uuid,
            patient_data,
            audit_context=audit_context_from_request(request),
        )
    except PatientIdentifierAlreadyExistsError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A patient with this patient ID already exists for your account",
        ) from exc
    if updated_patient is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        )
    return PatientRead.model_validate(updated_patient)


@router.delete(
    "/{patient_uuid}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_class=Response,
    summary="Delete a patient",
    description=endpoint_description(
        "Delete a patient that has no prediction history.",
        "DELETE /patients/550e8400-e29b-41d4-a716-446655440000",
        "No response body.",
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — patient does not exist or is not owned by this doctor.",
            "409 Conflict — patient has prediction history.",
            "422 Unprocessable Entity — patient UUID is invalid.",
        ],
        ["204 No Content", "401 Unauthorized", "403 Forbidden", "404 Not Found", "409 Conflict", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_204_NO_CONTENT: {"description": "Patient deleted; no response body."},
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
        status.HTTP_409_CONFLICT: error_response(
            "Patient has prediction history",
            "Patient has prediction history and cannot be deleted",
        ),
        422: error_response(
            "Invalid patient UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def delete_patient_route(
    patient_uuid: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> Response:
    try:
        deleted = await delete_patient(
            db,
            doctor.id,
            patient_uuid,
            audit_context=audit_context_from_request(request),
        )
    except PatientHasPredictionHistoryError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Patient has prediction history and cannot be deleted",
        ) from exc
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Patient not found",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
