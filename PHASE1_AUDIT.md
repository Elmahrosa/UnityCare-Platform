# Phase 1 — Repository and Dependency Audit Inventory

**Audited ref:** `prod-hardening`, based on `2229c732c9eebd0ccbc5beb81699bee4d03a445c`  
**Audit status:** Repository inventory and source inspection performed through GitHub APIs. Runtime build/test/lint commands and image builds could not be executed in this session because no shell, Actions dispatch, or container execution tool is available. No output below should be read as a passing verification.

## Architecture and tree

- `backend/`: Python 3.12, FastAPI, Pydantic v2, SQLAlchemy async, asyncpg/PostgreSQL, Alembic, Redis, JWT (`python-jose`), bcrypt, MFA/TOTP, OpenTelemetry. Runtime API is `backend/app/main.py`; routers live in `backend/app/api/v1/`; models, schemas, services, middleware, seed scripts and pytest suite are separated under `backend/app/`, `backend/scripts/`, and `backend/tests/`.
- `frontend/`: Next.js 15 App Router, React 19, TypeScript 5.7, Tailwind, Jest/Testing Library, locales under `frontend/i18n/`, role dashboards under `frontend/app/[locale]/`, API client and demo fixture data under `frontend/lib/`.
- `backend/alembic/`: one initial PostgreSQL schema migration (`001_initial_schema.py`). Models include users/sessions, FHIR patients, consent/version, audit, medical records, vitals, appointments, ICD codes, and research studies/cohorts/access decisions.
- `audit/` and `audit-data/`: standalone audit verification utilities and tracked audit data. The active application audit implementation is `backend/app/services/audit.py` with `AuditEvent` in `backend/app/models/audit.py`.
- `infra/`, root `nginx.conf`, `docker-compose.yml`, and per-app Dockerfiles: observability/configuration and container deployment. CI workflows: `.github/workflows/{ci,audit,deploy,release,validate}.yml`.
- `archive/`: legacy implementation snapshots, including older hospital/UCH code. These are not the active FastAPI/Next runtime and should not be mistaken for live clinical modules.

## Manifests and dependency inventory

- `backend/requirements.txt` pins core FastAPI, Uvicorn, SQLAlchemy, asyncpg, Alembic, Pydantic, JWT, bcrypt, Redis, and OpenTelemetry versions; test and metrics dependencies include ranges rather than exact pins. There is no backend hash-locked requirements/constraints file.
- `frontend/package.json` declares Next/React and test/build libraries; `frontend/package-lock.json` is present and `npm ci` is the CI install path.
- No active root `package.json` was present in the recursive tree; legacy dependency descriptions in old audit/docs should not be treated as active manifests.
- `backend/Dockerfile` is single-stage Python and installs build tools into the runtime image. `frontend/Dockerfile` is multi-stage and expects Next standalone output. Root `docker-compose.yml` runs Postgres, Redis, backend, and frontend; it does not define a production TLS proxy or backup worker.

## Findings grounded in active source

1. **Role model is narrower than requested:** `UserRole` currently defines patient/provider/admin/auditor only. It does not encode SuperAdmin, HospitalAdmin, Doctor, Nurse, Pharmacist, or LabTech as distinct roles.
2. **No hospital/tenant ownership boundary in the inspected active user, patient, medical-record, appointment, or vitals models.** `get_patient_scope` narrows a patient to their own user ID, but admin/provider access is unrestricted; this is not multi-hospital isolation.
3. **Appointment lifecycle is incomplete:** active enum is pending/in_progress/completed/cancelled; appointment creation inserts directly without availability/overlap checking in `MedicalService.create_appointment`. No slot duration/calendar/queue transitions are represented in this model.
4. **No active telemedicine router/session model was found in the enumerated active FastAPI modules.** Legacy/archive references are not an implementation.
5. **Medical record mutation/version lifecycle is partial:** create/read/list/delete methods exist; no update/version-history entity was found in the active medical model/service inspection. Data is JSON and text fields are not visibly encrypted at application layer in that model.
6. **Audit-chain implementation exists** (`AuditService`) and chain verification endpoint is exposed; required richer rationale/input hash/rule/model fields and external TEOS anchoring are not established by the inspected audit schema/service. Audit logging is invoked for selected medical mutations, not demonstrably every sensitive read/action.
7. **Frontend demo fallback is enabled by default in development and mock data is in active client code.** Admin/patient pages fall back to fixtures on missing auth or request failures. Ensure this mode is disabled in production and never mistaken for real patient data.
8. **Configuration:** `backend/app/config.py` exits on missing DB/JWT/encryption values, while root compose defaults Postgres password to `postgres` and requires secrets from `.env`. Production readiness depends on strong deployment secrets and external infrastructure configuration.
9. **Deployment gap:** existing compose is a development stack (direct DB/Redis ports, no TLS reverse proxy/backup worker). Docker compose and Docker image builds are specified in CI, but no production compose file exists in the enumerated tree.
10. **Historical audit docs conflict with current stack.** For example, `AUDIT-01-Architecture.md` describes an Express/MongoDB platform and `docs/README.md` describes Node/MongoDB; current active README and code use FastAPI/Postgres/Next.js. These historical materials should be reconciled before relying on them as architecture evidence.

## Baseline verification status (not executed here)

The repository CI definition `.github/workflows/ci.yml` specifies:

```text
Frontend (working-directory frontend): npm ci → npm run lint → npm test → npm run build
Backend (working-directory backend): pip install -r requirements.txt → pip install ruff → ruff check app/ → pytest -v --tb=short
Containers: docker build -t unitycare-backend ./backend; docker build -t unitycare-frontend ./frontend
```

This session cannot invoke those commands, capture terminal output, or dispatch a workflow. Thus the exact baseline errors and pass/fail results are **unknown**, not clean. Recent Actions metadata includes a failing Dependabot validation run for an unrelated Next.js update; it is not a baseline run on `prod-hardening`, and its logs do not establish this branch's status. The CI workflow currently targets pushes/PRs to `main`, not the new `prod-hardening` branch.

## Phase 1 conclusion

The active product is a healthcare trust/compliance foundation with identity, consent, audit, FHIR patients, medical records, vitals, appointments, research compliance, and frontend dashboards. The requested full hospital/telemedicine platform and complete production launch controls exceed the implemented active modules. No claim of production readiness or passing checks is made. Proceeding to Phase 2 requires implementing bounded, testable improvements and arranging CI execution; a human or CI runner with shell/container access must run the baseline commands to provide actual terminal verification.