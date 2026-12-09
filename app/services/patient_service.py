from datetime import date, datetime, time, timedelta, timezone
from math import ceil
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.patient import Patient
from app.models.prediction import Prediction
from app.schemas.patient import (
    PatientCreate,
    PatientSortField,
    PatientSortOrder,
    PatientUpdate,
)
from app.services.audit_service import (
    AuditAction,
    AuditContext,
    record_audit_log,
)
from app.utils.sql import contains_pattern

MAX_PATIENT_OFFSET = 1_000_000


class PatientIdentifierAlreadyExistsError(Exception):
    """Raised when a patient record already uses the supplied patient identifier."""


class PatientHasPredictionHistoryError(Exception):
    """Raised when deleting a patient would remove its prediction history."""


class InvalidPatientListQueryError(ValueError):
    """Raised when patient filters or pagination parameters conflict."""


async def create_patient(
    db: AsyncSession,
    doctor_id: UUID,
    patient_data: PatientCreate,
    *,
    audit_context: AuditContext | None = None,
) -> Patient:
    patient_id = patient_data.patient_id.strip()
    existing_patient_id = await db.scalar(
        select(Patient.id).where(
            Patient.doctor_id == doctor_id,
            Patient.patient_id == patient_id,
        )
    )
    if existing_patient_id is not None:
        raise PatientIdentifierAlreadyExistsError

    patient = Patient(
        doctor_id=doctor_id,
        patient_id=patient_id,
        name=patient_data.name,
        age=patient_data.age,
        gender=patient_data.gender,
        phone=patient_data.phone,
        email=str(patient_data.email) if patient_data.email is not None else None,
        address=patient_data.address,
    )
    db.add(patient)
    try:
        if audit_context is not None:
            await db.flush()
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.PATIENT_CREATED,
                resource="patient",
                resource_id=patient.id,
                context=audit_context,
            )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if (
            getattr(exc.orig, "constraint_name", None)
            == "uq_patients_doctor_id_patient_id"
        ):
            raise PatientIdentifierAlreadyExistsError from exc
        raise

    await db.refresh(patient)
    return patient


async def get_patient(
    db: AsyncSession,
    doctor_id: UUID,
    patient_uuid: UUID,
) -> Patient | None:
    return await db.scalar(
        select(Patient).where(
            Patient.id == patient_uuid,
            Patient.doctor_id == doctor_id,
        )
    )


async def list_patients(
    db: AsyncSession,
    *,
    doctor_id: UUID,
    search: str | None,
    page: int,
    page_size: int,
    name: str | None = None,
    patient_id: str | None = None,
    gender: str | None = None,
    age: int | None = None,
    min_age: int | None = None,
    max_age: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort_by: PatientSortField = "created_at",
    sort_order: PatientSortOrder = "desc",
) -> tuple[list[Patient], int, int]:
    if page < 1:
        raise InvalidPatientListQueryError("page must be at least 1")
    if page_size < 1 or page_size > 100:
        raise InvalidPatientListQueryError("page_size must be between 1 and 100")
    offset = (page - 1) * page_size
    if offset > MAX_PATIENT_OFFSET:
        raise InvalidPatientListQueryError(
            "Requested page is too deep; narrow the filters or choose a smaller page"
        )
    if age is not None and (min_age is not None or max_age is not None):
        raise InvalidPatientListQueryError(
            "Use either age or an age range, not both"
        )
    if min_age is not None and max_age is not None and min_age > max_age:
        raise InvalidPatientListQueryError(
            "min_age must be less than or equal to max_age"
        )
    for age_value in (age, min_age, max_age):
        if age_value is not None and not 0 <= age_value <= 130:
            raise InvalidPatientListQueryError("Age filters must be between 0 and 130")
    if date_from is not None and date_to is not None and date_from > date_to:
        raise InvalidPatientListQueryError(
            "date_from must be on or before date_to"
        )

    filters = [Patient.doctor_id == doctor_id]
    search_term = search.strip() if search is not None else ""
    if search_term:
        pattern = contains_pattern(search_term)
        filters.append(
            or_(
                Patient.patient_id.ilike(pattern, escape="\\"),
                Patient.name.ilike(pattern, escape="\\"),
                Patient.email.ilike(pattern, escape="\\"),
                Patient.phone.ilike(pattern, escape="\\"),
            )
        )
    if name is not None:
        name_filter = name.strip()
        if not name_filter:
            raise InvalidPatientListQueryError("name filter must not be blank")
        filters.append(
            Patient.name.ilike(contains_pattern(name_filter), escape="\\")
        )
    if patient_id is not None:
        patient_id_filter = patient_id.strip()
        if not patient_id_filter:
            raise InvalidPatientListQueryError("patient_id filter must not be blank")
        filters.append(Patient.patient_id == patient_id_filter)
    if gender is not None:
        filters.append(Patient.gender.ilike(gender))
    if age is not None:
        filters.append(Patient.age == age)
    if min_age is not None:
        filters.append(Patient.age >= min_age)
    if max_age is not None:
        filters.append(Patient.age <= max_age)
    if date_from is not None:
        filters.append(
            Patient.created_at
            >= datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        )
    if date_to is not None:
        if date_to == date.max:
            filters.append(
                Patient.created_at
                <= datetime.combine(date_to, time.max, tzinfo=timezone.utc)
            )
        else:
            filters.append(
                Patient.created_at
                < datetime.combine(
                    date_to + timedelta(days=1),
                    time.min,
                    tzinfo=timezone.utc,
                )
            )

    sort_columns = {
        "created_at": Patient.created_at,
        "updated_at": Patient.updated_at,
        "name": Patient.name,
        "patient_id": Patient.patient_id,
        "gender": Patient.gender,
        "age": Patient.age,
    }
    if sort_by not in sort_columns:
        raise InvalidPatientListQueryError("Unsupported patient sort field")
    if sort_order not in ("asc", "desc"):
        raise InvalidPatientListQueryError("sort_order must be 'asc' or 'desc'")
    sort_column = sort_columns[sort_by]
    primary_order = (
        sort_column.asc() if sort_order == "asc" else sort_column.desc()
    )

    result = await db.execute(
        select(Patient, func.count().over())
        .where(*filters)
        .order_by(primary_order, Patient.id.asc())
        .offset(offset)
        .limit(page_size)
    )
    rows = result.all()
    if rows:
        patients = [row[0] for row in rows]
        total_count = int(rows[0][1])
    else:
        total = await db.scalar(
            select(func.count(Patient.id)).where(*filters)
        )
        patients = []
        total_count = int(total or 0)

    total_pages = ceil(total_count / page_size) if total_count else 0
    return patients, total_count, total_pages


async def update_patient(
    db: AsyncSession,
    doctor_id: UUID,
    patient_uuid: UUID,
    patient_data: PatientUpdate,
    *,
    audit_context: AuditContext | None = None,
) -> Patient | None:
    patient = await get_patient(db, doctor_id, patient_uuid)
    if patient is None:
        return None

    updates = patient_data.model_dump(exclude_unset=True)
    if "patient_id" in updates:
        patient_id = updates["patient_id"]
        existing_patient_id = await db.scalar(
            select(Patient.id).where(
                Patient.doctor_id == doctor_id,
                Patient.patient_id == patient_id,
                Patient.id != patient.id,
            )
        )
        if existing_patient_id is not None:
            raise PatientIdentifierAlreadyExistsError
        updates["patient_id"] = patient_id.strip()

    if "email" in updates and updates["email"] is not None:
        updates["email"] = str(updates["email"])

    for field_name, value in updates.items():
        setattr(patient, field_name, value)

    try:
        if audit_context is not None:
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.PATIENT_UPDATED,
                resource="patient",
                resource_id=patient.id,
                context=audit_context,
            )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if (
            getattr(exc.orig, "constraint_name", None)
            == "uq_patients_doctor_id_patient_id"
        ):
            raise PatientIdentifierAlreadyExistsError from exc
        raise

    await db.refresh(patient)
    return patient


async def delete_patient(
    db: AsyncSession,
    doctor_id: UUID,
    patient_uuid: UUID,
    *,
    audit_context: AuditContext | None = None,
) -> bool:
    patient = await get_patient(db, doctor_id, patient_uuid)
    if patient is None:
        return False

    has_prediction_history = await db.scalar(
        select(Prediction.prediction_id)
        .where(Prediction.patient_id == patient.id)
        .limit(1)
    )
    if has_prediction_history is not None:
        raise PatientHasPredictionHistoryError

    try:
        if audit_context is not None:
            await record_audit_log(
                db,
                doctor_id=doctor_id,
                action=AuditAction.PATIENT_DELETED,
                resource="patient",
                resource_id=patient.id,
                context=audit_context,
            )
        await db.delete(patient)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if getattr(exc.orig, "constraint_name", None) == "fk_predictions_patient_id_patients":
            raise PatientHasPredictionHistoryError from exc
        raise
    return True
