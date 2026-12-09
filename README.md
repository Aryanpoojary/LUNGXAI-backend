# LungXAI backend

Requires Python 3.13 or newer and PostgreSQL.

## Local setup

From this directory, create and activate a virtual environment, then install
the dependencies:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
.\.venv\Scripts\python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Copy the generated value into `JWT_SECRET_KEY` in `.env`, and set `DATABASE_URL`
to your local PostgreSQL connection. Create the initial schema, then start the
API:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

The health endpoint is available at `http://localhost:8000/health`. Interactive
API documentation is available at `http://localhost:8000/docs`.

## Authentication

- `POST /auth/register` remains available for compatibility but returns
  `403 Forbidden`; public registration is disabled.
- `POST /auth/login` accepts OAuth2 form fields; use the email as `username`.
  It returns a short-lived access token and a refresh token.
- `POST /auth/refresh` rotates a refresh token; each refresh token can be used
  only once.
- `POST /auth/password/change` verifies the current password and invalidates
  all existing sessions.
- `POST /auth/logout` revokes all refresh sessions and invalidates current
  access tokens.
- `GET /auth/me` requires an `Authorization: Bearer <access-token>` header.

Passwords are hashed with bcrypt. Access tokens use the configured JWT secret
and expire after the configured interval. Refresh tokens expire after
`JWT_REFRESH_TOKEN_EXPIRE_DAYS` (14 days by default). Tokens validate their
issuer, audience, type, role, and version; expired or invalid tokens receive
`401 Unauthorized`. Passwords must have at least 12 characters and include at
least three of lowercase, uppercase, digits, and symbols. Email addresses are
trimmed and case-normalized before storage and login lookup. Existing access
tokens issued before the auth migration must be replaced by logging in again.
Failed logins are throttled in PostgreSQL using short-lived, HMAC-hashed
account/source and source buckets. Five failures for one account/source pair
or 30 failures from one source within 15 minutes trigger a temporary 15-minute
block; successful login clears that account/source bucket.
Password changes reject the current password and the previous five passwords.
Apply the latest Alembic migrations before starting the API.

Provision accounts from this directory using the CLI. It prompts for the
password without echoing it:

```powershell
.\.venv\Scripts\python.exe -m app.auth.provision_user --role Admin --full-name "Clinic Admin" --email admin@example.com
.\.venv\Scripts\python.exe -m app.auth.provision_user --role Doctor --full-name "Doctor Name" --email doctor@example.com
```

In the ownership-only access policy, Admin accounts are for account
provisioning and do not have access to clinical-data endpoints. Only Doctor
accounts can access patient, prediction, report, analysis, and analytics
endpoints.

## Patient management

Patient CRUD endpoints are available under `/patients` and require an active
Doctor Bearer token. Each new patient is assigned to the authenticated Doctor;
the owner cannot be supplied or changed by the request. List requests support
`search`, `page`, and `page_size`, plus `name`, `patient_id`, `gender`, `age`,
`min_age`, and `max_age` filters. `name` is a case-insensitive substring;
`patient_id` is exact; use either an exact `age` or an age range. Sorting uses
`sort_by` (`created_at`, `updated_at`, `name`, `patient_id`, `gender`, or `age`)
and `sort_order` (`asc` or `desc`). Doctors receive `404` when requesting a
patient owned by another Doctor. External `patient_id` values are unique
within each Doctor's records.

## Prediction history

Prediction history endpoints are available under `/predictions` and require an
active Doctor Bearer token. Every query is restricted to that Doctor's
patients. Create a record with `POST`, list history with `GET` (optionally
filtered by the patient's UUID `id`), retrieve a record by its prediction UUID,
and delete it with `DELETE`. `patient_id` in a prediction request is the
patient's UUID `id` (not the external patient identifier); confidence and
uncertainty are values from 0 to 1. Patient deletion returns `409 Conflict`
while prediction history exists, preserving that history.

## Analytics

`GET /analytics/dashboard` requires an active Doctor Bearer token and only
aggregates that Doctor's patients and predictions. It returns patient/prediction
totals, today's and this month's predictions (UTC), disease distribution,
average confidence and uncertainty, the latest 10 predictions, and monthly
counts for the current and previous 11 calendar months (UTC). Monthly chart
data includes zero-count months; averages are `null` when no predictions exist.

## AI image analysis

`POST /analysis/analyze` requires an active Doctor Bearer token and
accepts only multipart form fields `patient_id` (an existing patient UUID) and
`image`. The patient must belong to the authenticated Doctor. It accepts
validated PNG, JPEG, or DICOM Part 10 files up to 25 MB, with a single safe
filename extension and dimensions of at least 32x32 and at most 30 million
pixels. Executable, ZIP, PDF, malformed, and unsupported files are rejected.
The upload is written to a generated temporary filename for inference and
removed after processing. The stored prediction uses a generated
`temporary://` image reference; the uploaded image itself is not retained.

At startup the backend loads `app.services.model_loader.load_model()` once and
uses the `preprocess_image`, `predict`, `generate_gradcam`, and
`estimate_uncertainty` interfaces from the corresponding `app.services`
modules. Those AI modules are not included in this repository yet. The API and
health endpoint can start without them, but analysis returns `503` until the
modules are provided. Prediction output includes probabilities, class index,
disease, confidence, uncertainty, source, AI model version, inference time in
milliseconds, Grad-CAM availability, and prediction timestamp. Set
`AI_MODEL_VERSION` to the deployed model's version in `.env`; it defaults to
`unknown` until configured. Predictions created through `POST /predictions`
are marked `Manual`; analysis results are marked `AI`. The service layer also
supports `Imported` records.

The implementation modules must expose these synchronous functions:

```python
# app/services/model_loader.py
def load_model() -> object: ...

# app/services/preprocessing.py
def preprocess_image(image_path: str) -> object: ...

# app/services/prediction.py
def predict(model: object, processed_image: object) -> dict[str, object]: ...

# app/services/gradcam.py
from pathlib import Path

def generate_gradcam(
    model: object,
    processed_image: object,
    class_index: int,
) -> str | Path: ...

# app/services/uncertainty.py
def estimate_uncertainty(model: object, processed_image: object) -> float: ...
```

`predict` must return `predicted_disease`, `confidence`, `probabilities`, and
`class_index`; the backend validates those values against
`ModelPredictionResult`. `AIInferenceService` owns the function call sequence,
result validation, and inference thread handling. The analysis route receives
an `AIAnalyzer` implementation through dependency injection; API routes and
database code do not import or invoke the AI function modules directly.

## PDF reports

`POST /predictions/{prediction_id}/report` generates and downloads a PDF
containing a hospital logo placeholder, doctor and patient details, prediction
source, confidence, disease probabilities, uncertainty, AI model version,
inference time, prediction timestamp, and Grad-CAM image or placeholder. The
report uses a paginated clinical layout with a confidentiality footer. The
response includes `X-Report-ID`; stored reports can be downloaded again from
`GET /reports/{report_id}/download`. Both endpoints require an active Doctor
Bearer token and only allow access to reports for that Doctor's patients. PDF
bytes and metadata are stored in PostgreSQL. Predictions with stored reports
cannot be deleted.

Grad-CAM images are fetched only from explicitly allowlisted HTTPS hosts.
Set `GRADCAM_ALLOWED_HOSTS` in `.env` to a comma-separated list of trusted
hostnames. Redirects and non-image content are rejected. If the image is
missing or unavailable, the PDF is still generated with a notice.

## Audit logs

`GET /audit` requires an active Doctor Bearer token and returns only that
Doctor's events, newest first. It supports `page`, `page_size` (maximum 100),
inclusive UTC `date_from` and `date_to` filters, an `action` filter, and
case-insensitive `search` across the action, resource, resource ID, IP address,
and user agent. Events are recorded for Doctor login/logout, patient
create/update/delete, prediction creation, report downloads, and analysis
start/completion. Business-event logs share the corresponding database
transaction; an analysis-start event is committed before inference so failed
analyses remain auditable. Client IPs are taken from the direct request
connection, not forwarded headers.

## Database migrations

Run Alembic commands from this directory. For example, after adding models:

```powershell
.\.venv\Scripts\python.exe -m alembic revision --autogenerate -m "describe change"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

The application does not create or alter database tables during startup;
Alembic is the source of truth for schema changes.

### Existing patient ownership

The schema before revision `20261203_05` did not store which Doctor owned a
patient, so ownership cannot be inferred safely from the existing database.
For an existing installation, stop application writes and first upgrade
through revision `20261204_09`:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade 20261204_09
```

Before upgrading to head, use a verified external ownership source to assign
each existing patient to its correct Doctor by updating `patients.doctor_id`.
Do not assign unverified records to a default or arbitrary Doctor. The final
migration checks that every patient has a valid Doctor owner and refuses to
enforce the constraint while any record is unmapped. After confirming that no
patient has a null or non-Doctor owner, run:

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
```
