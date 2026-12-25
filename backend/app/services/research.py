import re
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.research import (
    AccessPurpose,
    CohortType,
    ComplianceVerdict,
    IRBStatus,
    ResearchAccessLog,
    ResearchCohort,
    ResearchStudy,
)
from app.models.user import User, UserRole

_EU_EEA = frozenset({
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR",
    "HU", "IE", "IT", "LV", "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK",
    "SI", "ES", "SE", "IS", "LI", "NO",
})
_GLOBAL_TOKENS = frozenset({"GLOBAL", "WORLDWIDE", "ALL", "*"})
_DEFAULT_JURISDICTION = "US"


def _val(v):
    return v.value if hasattr(v, "value") else v


def _allowed_jurisdictions(scope: str | None) -> set[str] | None:
    """Parse a study's geographic scope into allowed country codes.

    ``None`` means unrestricted (global). An unrecognised token fails closed so
    a typo in a study's scope cannot silently grant cross-border access.
    """
    if not scope or not scope.strip():
        return None
    tokens = {t.strip().upper() for t in re.split(r"[,;\s]+", scope) if t.strip()}
    if tokens & _GLOBAL_TOKENS:
        return None
    allowed: set[str] = set()
    for token in tokens:
        if token in ("EU", "EEA", "EUROPE", "EU/EEA"):
            allowed |= _EU_EEA
        elif token in ("US", "USA"):
            allowed.add("US")
        elif token in ("UK", "GB"):
            allowed.add("GB")
        elif re.fullmatch(r"[A-Z]{2}", token):
            allowed.add(token)
        else:
            return set()
    return allowed


def _requester_jurisdictions(requester: User, jurisdiction: str | None = None) -> set[str]:
    """Resolve a requester's jurisdiction from an explicit value or locale tag.

    An explicit jurisdiction must be a known country/region code (fails closed
    otherwise). A bare language locale (e.g. ``en``) carries no country, so it
    resolves to the platform's default jurisdiction (``US``), matching the
    default on ``ResearchStudyCreate.geographic_scope`` and
    ``Consent.jurisdiction``; a regional locale (e.g. ``de-DE``) uses its region.
    """
    if jurisdiction is not None:
        raw = jurisdiction.strip().upper()
        if raw in ("EU", "EEA", "EUROPE"):
            return _EU_EEA | {"EU", "EEA"}
        for part in re.split(r"[-_]", raw):
            if re.fullmatch(r"[A-Z]{2}", part):
                return {part}
        return set()
    parts = re.split(r"[-_]", (requester.locale or "").strip().upper())
    for part in parts[1:]:
        if re.fullmatch(r"[A-Z]{2}", part):
            return {part}
    return {_DEFAULT_JURISDICTION}


class ResearchService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_study(self, **data) -> ResearchStudy:
        study = ResearchStudy(**data)
        self.db.add(study)
        await self.db.flush()
        return study

    async def get_study(self, study_id: uuid.UUID) -> ResearchStudy | None:
        result = await self.db.execute(
            select(ResearchStudy).options(selectinload(ResearchStudy.cohorts)).where(ResearchStudy.id == study_id)
        )
        return result.scalar_one_or_none()

    async def list_studies(self, skip: int = 0, limit: int = 50) -> list[ResearchStudy]:
        result = await self.db.execute(
            select(ResearchStudy).options(selectinload(ResearchStudy.cohorts)).offset(skip).limit(limit)
        )
        return list(result.scalars().all())

    async def update_irb_status(self, study_id: uuid.UUID, status: IRBStatus, approval_date: datetime | None = None, expiry_date: datetime | None = None) -> ResearchStudy | None:
        study = await self.get_study(study_id)
        if not study:
            return None
        study.irb_status = status
        if approval_date:
            study.irb_approval_date = approval_date
        if expiry_date:
            study.irb_expiry_date = expiry_date
        await self.db.flush()
        return study

    async def create_cohort(self, **data) -> ResearchCohort:
        if isinstance(data.get("study_id"), str):
            data["study_id"] = uuid.UUID(data["study_id"])
        cohort = ResearchCohort(**data)
        self.db.add(cohort)
        await self.db.flush()
        return cohort

    async def get_cohort(self, cohort_id: uuid.UUID) -> ResearchCohort | None:
        result = await self.db.execute(select(ResearchCohort).where(ResearchCohort.id == cohort_id))
        return result.scalar_one_or_none()

    def evaluate_compliance(
        self,
        study: ResearchStudy,
        cohort: ResearchCohort | None,
        requester: User,
        purpose: AccessPurpose,
        jurisdiction: str | None = None,
    ) -> tuple[ComplianceVerdict, str, dict]:
        dimensions = {}

        # Dimension 1: IRB status
        irb_str = _val(study.irb_status)
        irb_ok = irb_str == IRBStatus.APPROVED.value
        if study.irb_expiry_date:
            expiry = study.irb_expiry_date if study.irb_expiry_date.tzinfo else study.irb_expiry_date.replace(tzinfo=UTC)
            if expiry < datetime.now(UTC):
                irb_ok = False
        dimensions["irb_status"] = {
            "passed": irb_ok,
            "detail": f"IRB is {irb_str}, expires {study.irb_expiry_date.isoformat() if study.irb_expiry_date else 'N/A'}"
        }

        # Dimension 2: Study active
        active_ok = study.is_active
        dimensions["study_active"] = {"passed": active_ok, "detail": f"Study is {'active' if active_ok else 'inactive'}"}

        # Dimension 3: Role
        role_str = _val(requester.role)
        purpose_str = _val(purpose)
        role_ok = role_str in (UserRole.ADMIN.value, UserRole.PROVIDER.value) or purpose_str == AccessPurpose.AUDIT.value
        dimensions["role_authorization"] = {
            "passed": role_ok,
            "detail": f"Requester role is {role_str}"
        }

        # Dimension 4: Cohort scope
        cohort_ok = True
        cohort_detail = "No cohort restriction"
        if cohort:
            ctype_str = _val(cohort.cohort_type)
            cohort_ok = bool(cohort.is_active)
            blinded_restricted = ctype_str == CohortType.BLINDED.value and purpose_str in (
                AccessPurpose.RESEARCH.value,
                AccessPurpose.COLLABORATION.value,
            )
            if blinded_restricted:
                cohort_ok = False
                cohort_detail = (
                    f"Cohort '{cohort.name}' is blinded; {purpose_str} access is not permitted "
                    f"(only audit or quality assurance may inspect a blinded cohort)"
                )
            else:
                cohort_detail = f"Cohort '{cohort.name}' is {'active' if cohort_ok else 'inactive'}, type={ctype_str}"
        dimensions["cohort_scope"] = {"passed": cohort_ok, "detail": cohort_detail}

        # Dimension 5: Purpose alignment
        purpose_ok = True
        if cohort and cohort.allowed_purposes:
            purpose_ok = purpose_str in cohort.allowed_purposes
        dimensions["purpose_alignment"] = {
            "passed": purpose_ok,
            "detail": f"Purpose '{purpose_str}' is {'allowed' if purpose_ok else 'not allowed'} for this cohort"
        }

        # Dimension 6: Geographic scope
        allowed = _allowed_jurisdictions(study.geographic_scope)
        requester_regions = _requester_jurisdictions(requester, jurisdiction)
        if allowed is None:
            geo_ok = True
            geo_detail = f"Geographic scope: unrestricted ({study.geographic_scope or 'global'})"
        else:
            geo_ok = bool(requester_regions & allowed)
            geo_detail = (
                f"Geographic scope: study permits {study.geographic_scope}; "
                f"requester jurisdiction {', '.join(sorted(requester_regions))} "
                f"{'is permitted' if geo_ok else 'is not permitted'}"
            )
        dimensions["geographic_scope"] = {"passed": geo_ok, "detail": geo_detail}

        # Dimension 7: Data classification
        class_str = _val(study.data_classification)
        class_ok = role_str == UserRole.ADMIN.value or class_str not in ("restricted", "phi")
        dimensions["data_classification"] = {
            "passed": class_ok,
            "detail": f"Data classification: {class_str}"
        }

        passed = all(d["passed"] for d in dimensions.values())
        verdict = ComplianceVerdict.GRANTED if passed else ComplianceVerdict.DENIED

        if passed:
            explanation = (
                f"Access GRANTED for {requester.full_name} to study '{study.name}' "
                f"for purpose '{purpose_str}'. All 7 compliance dimensions satisfied: "
                f"IRB approved, study active, role authorized, cohort accessible, "
                f"purpose aligned, geographic scope compatible, data classification appropriate."
            )
        else:
            failed = [k for k, v in dimensions.items() if not v["passed"]]
            explanation = (
                f"Access DENIED for {requester.full_name} to study '{study.name}' "
                f"for purpose '{purpose_str}'. {len(failed)} dimension(s) failed: "
                f"{', '.join(failed)}. {dimensions[failed[0]]['detail']}"
            )

        return verdict, explanation, dimensions

    async def request_access(
        self,
        study_id: uuid.UUID,
        cohort_id: uuid.UUID | None,
        purpose: AccessPurpose,
        requester: User,
        jurisdiction: str | None = None,
    ) -> ResearchAccessLog:
        study = await self.get_study(study_id)
        if not study:
            raise ValueError("Study not found")

        cohort = None
        if cohort_id:
            cohort = await self.get_cohort(cohort_id)
            if not cohort:
                raise ValueError("Cohort not found")

        verdict, explanation, dimensions = self.evaluate_compliance(
            study, cohort, requester, purpose, jurisdiction=jurisdiction
        )

        log = ResearchAccessLog(
            study_id=study_id,
            cohort_id=cohort_id,
            requester_id=requester.id,
            purpose=purpose,
            verdict=verdict,
            explanation=explanation,
            dimensions_evaluated=dimensions,
        )
        self.db.add(log)
        await self.db.flush()
        return log

    async def get_access_logs(
        self,
        study_id: uuid.UUID | None = None,
        skip: int = 0,
        limit: int = 50,
    ) -> list[ResearchAccessLog]:
        query = select(ResearchAccessLog).order_by(ResearchAccessLog.access_time.desc())
        if study_id:
            query = query.where(ResearchAccessLog.study_id == study_id)
        query = query.offset(skip).limit(limit)
        result = await self.db.execute(query)
        return list(result.scalars().all())
