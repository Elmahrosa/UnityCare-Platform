# UnityCare Platform — Research Compliance Infrastructure

Deterministic policy evaluation with rule-generated audit explanations for regulated biomedical data.

Built on a production-hardened healthcare platform: SHA-256 audit chains, FHIR R4, RBAC, MFA, consent management — extended for multi-site study governance and IRB-compliant data sharing.

- **Live:** [health.elmahrosa.org](https://health.elmahrosa.org)
- **API:** [api.elmahrosa.org](https://api.elmahrosa.org)
- **Dev Portal:** [developers.elmahrosa.org](https://developers.elmahrosa.org)
**Source:** [github.com/Elmahrosa/UnityCare-Platform](https://github.com/Elmahrosa/UnityCare-Platform)

---

## Problem

When life sciences institutions like Gladstone Institutes share datasets (e.g., Krogan Lab SARS-CoV-2 PPI networks, Pollard Lab MPRA data) with collaborators, there is **no audit trail** for who accessed what, for what purpose, and whether that access was IRB-compliant. An IRB audit today cannot answer "who downloaded the SARS-CoV-2 interactome and why?"

## Solution

UnityCare adds a **deterministic compliance layer** on top of a production-hardened platform. Every data access request evaluates **7 policy dimensions** simultaneously:

| Dimension | Description |
|-----------|-------------|
| IRB Status | Approval current and not expired |
| Study Active | Study enrollment not closed |
| Role Authorization | Requester has appropriate role |
| Cohort Scope | Access respects cohort blinding/control |
| Purpose Alignment | Requested use matches allowed purposes |
| Geographic Scope | Data transfer complies with jurisdiction |
| Data Classification | Sensitivity level permits access |

The policy engine renders the deterministic verdict into an **IRB-ready policy explanation** — human-readable explanations derived from the seven evaluated dimensions that compliance officers can actually use.

---

## Demo

A researcher requests access to the Krogan Lab SARS-CoV-2 PPI interactome:

```
Study:      GLAD-2026-001 — SARS-CoV-2 Host Protein Interaction Network
Request:    Download full interactome dataset
Purpose:    Research
Decision:   ✅ Approved

Deterministic Policy Explanation:
"Access GRANTED for Dr. Ahmed Al-Qahtani to study 'SARS-CoV-2 Host Protein 
Interaction Network' for purpose 'research'. All 7 compliance dimensions 
satisfied: IRB approved (expires 2027-10-31), study active, role authorized 
(Provider), cohort accessible (open), purpose aligned with cohort configuration, 
geographic scope compatible (US), data classification appropriate (confidential)."
```

Try it: `POST /api/v1/research/access`

---

## Built with Claude

UnityCare uses **Claude Code** (Anthropic) for:

- Backend API architecture and implementation
- Security middleware and audit chain design
- Policy reasoning engine logic
- Test generation (54+ tests across 8 modules)
- Documentation generation

**Runtime policy explanations** are produced by the deterministic engine in `backend/app/services/research.py`:

- Seven-dimension compliance evaluation and human-readable explanations
- Structured `dimensions_evaluated` stored on every access log
- IRB-ready explanation strings (template-based, no LLM call at runtime)

### AI Responsibility

UnityCare uses **deterministic policy evaluation** for all compliance and access control decisions. The policy engine renders **audit-ready explanations** from the evaluated dimensions; **no language model is called at runtime**. Every access verdict is rule-based, reproducible, and independently verifiable.

### MFA policy

**MFA is optional.** `POST /api/v1/auth/login` issues tokens on password alone so that newly assigned `admin` and `provider` users can enroll via `/auth/mfa/setup` and `/auth/mfa/enable`. Once enrolled (`mfa_enabled = true`), protected admin/provider API endpoints require MFA: `require_role` rejects tokens for `ADMIN` and `PROVIDER` users while `mfa_enabled` is false with HTTP 403 `MFA must be enabled for this role`.

---

## Platform Status

| Dimension | Status |
|---|---|
| **Production deployment** | ✅ Live on Railway |
| **Backend tests** | 54+ across 8 modules |
| **Frontend tests** | 15 across 5 suites |
| **MFA** | Optional at `/login`; required on protected admin/provider endpoints once enabled |
| **CI/CD** | GitHub Actions + Railway auto-deploy |
| **Security headers** | 9 headers (HSTS, CSP, XFO, etc.) |
| **Rate limiting** | Redis-backed with in-memory fallback |
| **Horizontal access control** | Patient-scoped on 8 endpoints |
| **Audit chain** | SHA-256 hash-linked, tamper-evident |
| **Research compliance API** | ✅ Studies, cohorts, access evaluation |
| **Consent management** | Versioned, jurisdiction-aware, purpose-scoped |
| **FHIR R4** | Patient resource CRUD with search |
| **ICD-10-CM** | Lookup table with search API |

---

## Production Architecture

```
                         ┌──────────────────────┐
                         │   health.elmahrosa   │ 🟢 Online
                         │   Next.js Frontend   │   Healthy
                         └──────────┬───────────┘
                                    │ HTTPS
                                    ▼
                         ┌──────────────────────┐
                         │   api.elmahrosa      │ 🟢 Online
                         │   FastAPI Backend     │   Healthy
                         └──────────┬───────────┘
                                    │ Internal
                                    ▼
                         ┌──────────────────────┐
                         │     PostgreSQL 16    │ 🟢 Online
                         │   Railway Plugin     │   Healthy
                         └──────────────────────┘
```

- **Deterministic verdicts.** Policy evaluation is rule-based — same inputs always produce the same verdict.
- **SHA-256 chained audit trails.** Events linked via `previous_hash → event_hash` chain. Chain integrity verifiable via `GET /api/v1/audit/verify`.
- **Fail-closed design.** No default-permit path. Missing consent, expired token, or missing role produces 403/401.
- **Layered enforcement:** Security headers → rate limiting → JWT → RBAC → horizontal access control → consent → compliance evaluation.

---

## Roadmap

**Completed:** Compliance Engine, SHA-256 Audit Chain, Deterministic Policy Explanations, FHIR R4, RBAC + MFA, ICD-10-CM, Horizontal Access Control, Rate Limiting

**In Progress:** Backend Unit Tests (admin + research modules)

**Planned:** Institution Deployments, External Integrations, Production Research Workflows, Multi-Institution Collaboration

---

## Quick Start

```bash
# Backend
cd backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # edit DATABASE_URL, JWT_SECRET
uvicorn app.main:app --reload --port 8000

# Frontend
cd frontend
cp .env.example .env.local   # set NEXT_PUBLIC_API_URL
npm install && npm run dev
```

### Seed demo data

```bash
python backend/scripts/seed.py              # users + patients + consents
python backend/scripts/seed_research.py     # Gladstone studies + cohorts
docker compose exec backend python -m scripts.seed_demo   # synthetic demo + logins, see DEMO.md
```

---

## Links

- **Frontend:** [health.elmahrosa.org](https://health.elmahrosa.org)
- **API:** [api.elmahrosa.org](https://api.elmahrosa.org)
- **API Docs:** [api.elmahrosa.org/docs](https://api.elmahrosa.org/docs)
- **Developer Portal:** [developers.elmahrosa.org](https://developers.elmahrosa.org)
- **Health Check:** [api.elmahrosa.org/health](https://api.elmahrosa.org/health)
- **Source:** [github.com/Elmahrosa/UnityCare-Platform](https://github.com/Elmahrosa/UnityCare-Platform)

---

*Built by Elmahrosa International. UnityCare builds with Claude by Anthropic, and Elmahrosa is working toward certification in the Claude Partner Network. Elmahrosa is not an Anthropic partner, and Anthropic has not reviewed or endorsed UnityCare.*
