"""Regressions for the four audited product claims (section 3.4).

Each test fails on the pre-fix code and passes once the claim is made true.
"""
import uuid
from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.research import (
    AccessPurpose,
    CohortType,
    DataClassification,
    IRBStatus,
    ResearchCohort,
    ResearchStudy,
)
from app.models.user import User, UserRole
from app.services.research import ResearchService
from app.utils.security import hash_password

ROOT = Path(__file__).resolve().parents[2]


def _approved_study(**overrides) -> ResearchStudy:
    data = {
        "name": "Claim Audit Study",
        "irb_status": IRBStatus.APPROVED,
        "data_classification": DataClassification.CONFIDENTIAL,
        "geographic_scope": "US",
        "principal_investigator": "Dr. Audit",
        "institution": "Audit University",
    }
    data.update(overrides)
    return ResearchStudy(**data)


class TestGeographicScopeClaim:
    async def test_geographic_scope_denies_out_of_scope_requester(
        self, db_session: AsyncSession, test_admin: User
    ):
        test_admin.locale = "en-US"
        service = ResearchService(db_session)
        study = _approved_study(geographic_scope="EU")
        db_session.add(study)
        await db_session.flush()

        verdict, explanation, dims = service.evaluate_compliance(
            study, None, test_admin, AccessPurpose.RESEARCH
        )
        assert dims["geographic_scope"]["passed"] is False
        assert "geographic_scope" in explanation
        assert verdict.value == "denied"

        study.geographic_scope = "US,EU"
        verdict, _, dims = service.evaluate_compliance(
            study, None, test_admin, AccessPurpose.RESEARCH
        )
        assert dims["geographic_scope"]["passed"] is True
        assert verdict.value == "granted"

        study.geographic_scope = "GLOBAL"
        _, _, dims = service.evaluate_compliance(study, None, test_admin, AccessPurpose.RESEARCH)
        assert dims["geographic_scope"]["passed"] is True


class TestBlindedCohortClaim:
    async def test_blinded_cohort_blocks_research_purpose(
        self, db_session: AsyncSession, test_admin: User
    ):
        service = ResearchService(db_session)
        study = _approved_study()
        db_session.add(study)
        await db_session.flush()
        cohort = ResearchCohort(
            study_id=study.id,
            name="Blinded Cohort",
            cohort_type=CohortType.BLINDED,
            is_active=True,
            allowed_purposes=["research", "audit"],
        )
        db_session.add(cohort)
        await db_session.flush()

        verdict, _explanation, dims = service.evaluate_compliance(
            study, cohort, test_admin, AccessPurpose.RESEARCH
        )
        assert dims["cohort_scope"]["passed"] is False
        assert "blinded" in dims["cohort_scope"]["detail"].lower()
        assert verdict.value == "denied"

        verdict, _, dims = service.evaluate_compliance(
            study, cohort, test_admin, AccessPurpose.AUDIT
        )
        assert dims["cohort_scope"]["passed"] is True
        assert verdict.value == "granted"


class TestClaudeNarrativeClaim:
    def test_public_docs_do_not_claim_a_model_that_is_not_called(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        landing = (ROOT / "frontend" / "public" / "landing.html").read_text(encoding="utf-8")
        backend_sources = "\n".join(
            p.read_text(encoding="utf-8", errors="ignore")
            for p in (ROOT / "backend" / "app").rglob("*.py")
        ).lower()

        assert "claude narrative" not in readme.lower()
        assert "claude narrative" not in landing.lower()
        assert "claude-generated" not in readme.lower()
        assert "claude-generated" not in landing.lower()
        assert "claude-powered" not in readme.lower()
        assert "claude-powered" not in landing.lower()
        assert "claude science" not in readme.lower()
        assert "anthropic" not in backend_sources
        assert "openai" not in backend_sources


class TestMFAOptionalityClaim:
    def test_docs_state_mfa_is_optional_at_login(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
        docs = (readme + "\n" + security).lower()
        assert "mfa is optional" in docs
        assert "/login" in docs
        assert "mfa_enabled" in docs

    async def test_login_enrollment_and_endpoint_enforcement(
        self, client: AsyncClient, db_session: AsyncSession, test_hospital
    ):
        user = User(
            id=uuid.uuid4(),
            email="nomfa-admin@test.com",
            password_hash=hash_password("TestPass123!"),
            full_name="No MFA Admin",
            role=UserRole.ADMIN,
            hospital_id=test_hospital.id,
            mfa_enabled=False,
        )
        db_session.add(user)
        await db_session.flush()

        resp = await client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "TestPass123!"},
        )
        assert resp.status_code == 200
        token = resp.json()["access_token"]
        protected = await client.get(
            "/api/v1/admin/users",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert protected.status_code == 403
        assert "MFA must be enabled" in protected.json()["detail"]
