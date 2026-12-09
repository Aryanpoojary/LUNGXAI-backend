from datetime import date
import json
from typing import Annotated
from uuid import UUID

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Path,
    Query,
    Request,
    Response,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.openapi import (
    binary_response_example,
    endpoint_description,
    error_response,
)
from app.api.audit_context import audit_context_from_request
from app.auth.dependencies import get_current_doctor
from app.database.session import get_db
from app.models.prediction_report import PredictionReport
from app.models.user import User
from app.schemas.report import (
    ReportSearchResponse,
    ReportSortField,
    ReportSortOrder,
)
from app.schemas.examples import EXAMPLE_DISEASE, REPORT_SEARCH_RESPONSE_EXAMPLE
from app.services.report_service import (
    InvalidReportSearchQueryError,
    PredictionNotFoundError,
    ReportNotFoundError,
    create_prediction_report,
    get_prediction_report,
    search_prediction_reports,
)

router = APIRouter(
    tags=["reports"],
)


def _download_response(report: PredictionReport) -> Response:
    return Response(
        content=report.pdf_data,
        media_type=report.content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{report.filename}"',
            "Cache-Control": "no-store",
            "X-Report-ID": str(report.report_id),
        },
    )


@router.get(
    "/reports",
    response_model=ReportSearchResponse,
    summary="Search generated reports",
    description=endpoint_description(
        "Search report metadata for the authenticated doctor's patients. The PDF bytes are not loaded into search results.",
        f"GET /reports?search=Alex&disease={EXAMPLE_DISEASE}&date_from=2026-01-01&date_to=2026-12-31&page=1&page_size=20&sort_by=generated_at&sort_order=desc",
        json.dumps(REPORT_SEARCH_RESPONSE_EXAMPLE, separators=(",", ":")),
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "422 Unprocessable Entity — filters or pagination are invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_200_OK: {
            "description": "Matching report metadata; PDF content is excluded.",
            "content": {
                "application/json": {
                    "examples": {
                        "success": {
                            "summary": "Matching report",
                            "value": REPORT_SEARCH_RESPONSE_EXAMPLE,
                        }
                    }
                }
            },
        },
        status.HTTP_401_UNAUTHORIZED: error_response(
            "Authentication required",
            "Could not validate credentials",
        ),
        status.HTTP_403_FORBIDDEN: error_response(
            "Doctor access required",
            "Doctor role required",
        ),
        status.HTTP_422_UNPROCESSABLE_CONTENT: error_response(
            "Invalid report search filters",
            "date_from must be on or before date_to",
        ),
    },
)
async def search_reports_route(
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    patient_id: Annotated[
        UUID | None,
        Query(examples=["550e8400-e29b-41d4-a716-446655440000"]),
    ] = None,
    prediction_id: Annotated[
        UUID | None,
        Query(examples=["550e8400-e29b-41d4-a716-446655440001"]),
    ] = None,
    disease: Annotated[
        str | None,
        Query(max_length=128, examples=[EXAMPLE_DISEASE]),
    ] = None,
    search: Annotated[
        str | None,
        Query(max_length=100, examples=["Alex"]),
    ] = None,
    date_from: Annotated[date | None, Query(examples=["2026-01-01"])] = None,
    date_to: Annotated[date | None, Query(examples=["2026-12-31"])] = None,
    page: Annotated[int, Query(ge=1, examples=[1])] = 1,
    page_size: Annotated[int, Query(ge=1, le=100, examples=[20])] = 20,
    sort_by: Annotated[
        ReportSortField,
        Query(examples=["generated_at"]),
    ] = "generated_at",
    sort_order: Annotated[
        ReportSortOrder,
        Query(examples=["desc"]),
    ] = "desc",
) -> ReportSearchResponse:
    try:
        items, total, total_pages = await search_prediction_reports(
            db,
            doctor_id=doctor.id,
            page=page,
            page_size=page_size,
            patient_id=patient_id,
            prediction_id=prediction_id,
            disease=disease,
            search=search,
            date_from=date_from,
            date_to=date_to,
            sort_by=sort_by,
            sort_order=sort_order,
        )
    except InvalidReportSearchQueryError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    return ReportSearchResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.post(
    "/predictions/{prediction_id}/report",
    status_code=status.HTTP_201_CREATED,
    response_class=Response,
    summary="Generate a prediction report",
    description=endpoint_description(
        "Generate and download a PDF report for a prediction owned by the authenticated doctor.",
        "POST /predictions/550e8400-e29b-41d4-a716-446655440001/report with an Authorization: Bearer <access-token> header.",
        "PDF attachment; the X-Report-ID response header identifies the stored report.",
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — prediction does not exist or is not owned by this doctor.",
            "422 Unprocessable Entity — prediction UUID is invalid.",
        ],
        ["201 Created", "401 Unauthorized", "403 Forbidden", "404 Not Found", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_201_CREATED: binary_response_example(
            "PDF report generated and returned as an attachment",
            "application/pdf",
            "Generated PDF",
            "%PDF-1.7 (binary report data)",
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
            "Prediction not found",
            "Prediction not found",
        ),
        422: error_response(
            "Invalid prediction UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def generate_prediction_report_route(
    prediction_id: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440001"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> Response:
    try:
        report = await create_prediction_report(
            db,
            doctor.id,
            prediction_id,
            audit_context=audit_context_from_request(request),
        )
    except PredictionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prediction not found",
        ) from exc
    return _download_response(report)


@router.delete(
    "/reports/{report_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a generated report",
)
async def delete_report(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _doctor: Annotated[User, Depends(get_current_doctor)],
) -> Response:
    report = await db.get(PredictionReport, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    await db.delete(report)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/reports/{report_id}/download",
    response_class=Response,
    summary="Download a stored report",
    description=endpoint_description(
        "Download a previously generated report owned by the authenticated doctor.",
        "GET /reports/550e8400-e29b-41d4-a716-446655440020/download with an Authorization: Bearer <access-token> header.",
        "PDF attachment; the X-Report-ID response header identifies the report.",
        [
            "401 Unauthorized — access token is missing or invalid.",
            "403 Forbidden — caller is not an active doctor.",
            "404 Not Found — report does not exist or is not owned by this doctor.",
            "422 Unprocessable Entity — report UUID is invalid.",
        ],
        ["200 OK", "401 Unauthorized", "403 Forbidden", "404 Not Found", "422 Unprocessable Entity"],
    ),
    responses={
        status.HTTP_200_OK: binary_response_example(
            "Stored PDF report returned as an attachment",
            "application/pdf",
            "Stored PDF",
            "%PDF-1.7 (binary report data)",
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
            "Report not found",
            "Report not found",
        ),
        422: error_response(
            "Invalid report UUID",
            "Input should be a valid UUID",
        ),
    },
)
async def download_prediction_report_route(
    report_id: Annotated[
        UUID,
        Path(examples=["550e8400-e29b-41d4-a716-446655440020"]),
    ],
    db: Annotated[AsyncSession, Depends(get_db)],
    doctor: Annotated[User, Depends(get_current_doctor)],
    request: Request,
) -> Response:
    try:
        report = await get_prediction_report(
            db,
            doctor.id,
            report_id,
            audit_context=audit_context_from_request(request),
        )
    except ReportNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Report not found",
        ) from exc
    return _download_response(report)


@router.delete(
    "/reports/{report_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a generated report",
)
async def delete_report(
    report_id: UUID,
    db: Annotated[AsyncSession, Depends(get_db)],
    _doctor: Annotated[User, Depends(get_current_doctor)],
) -> Response:
    report = await db.get(PredictionReport, report_id)
    if report is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report not found")
    await db.delete(report)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
