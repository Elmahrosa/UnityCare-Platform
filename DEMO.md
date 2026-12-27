# Demo environment

`backend/scripts/seed_demo.py` fills a database with synthetic data and demo
logins so a prospect can sign in and click through the product. Everything it
writes is fake: names are "Demo Patient Alpha" and friends, every address is on
`example.com` (reserved for documentation) and every phone number is in the
`+2000000000xx` range.

## What it creates

| Table | Rows | Notes |
|-------|------|-------|
| `hospitals` | 1 | "UnityCare Demo Hospital (synthetic data)" |
| `users` | 5 | 1 admin, 1 clinician, 3 patients, all with `@example.com` addresses |
| `patients` | 3 | FHIR R4 resources, tagged `unitycare-demo-seed/v1`, PHI fields encrypted with the deployment key |
| `consents` + `consent_versions` | 8 | active, revoked and expired rows so the consent screen has all three |
| `vitals` | 9 | a few readings per patient over the last week |
| `appointments` | 6 | four are today, so the clinician dashboard has a queue |
| `medical_records` + versions | 3 | one per patient, with ICD-10 codes |
| `icd_codes` | 8 | tagged with a demo catalogue category |
| `audit_events` | 8 | what the admin audit tab reads |

## Run it

Inside the compose network, so it uses the same `DATABASE_URL` and
`ENCRYPTION_KEY` as the app:

```bash
docker compose exec backend python -m scripts.seed_demo
```

Directly, from `backend/` with the same environment loaded:

```bash
python scripts/seed_demo.py
```

The script is idempotent: run it twice and the second run reports everything as
already present. It is additive by default and never modifies rows it did not
create. Each run also refreshes today's appointments onto today's date, so the
clinician queue does not go stale.

## Sign in

| Role | Email | Password |
|------|-------|----------|
| Admin | `demo.admin@example.com` | `DemoAdmin!2026` |
| Clinician (role `doctor`) | `demo.doctor@example.com` | `DemoClinician!2026` |
| Patient | `demo.patient1@example.com` | `DemoPatient!2026` |
| Patient | `demo.patient2@example.com` | `DemoPatient!2026` |
| Patient | `demo.patient3@example.com` | `DemoPatient!2026` |

Through the API:

```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"demo.admin@example.com","password":"DemoAdmin!2026"}'
```

### MFA and the admin login

The API requires MFA for the `admin` and `provider` roles
(`app/middleware/auth.py`, `require_role`). With MFA disabled, as seeded by
default, the admin login authenticates but every staff endpoint answers 403
"MFA must be enabled for this role". The clinician account uses the `doctor`
role and is not affected, so the clinical screens work without an authenticator.

If you need the admin screens without changing the app, seed with MFA enabled
and a fixed, documented TOTP secret:

```bash
docker compose exec backend python -m scripts.seed_demo --with-mfa
```

That prints the secret (`JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP`), which can be added
to any authenticator app as a time-based account.

## Reset

```bash
docker compose exec backend python -m scripts.seed_demo --reset
```

This removes the demo hospital and every row that belongs to it. Rows that
existed before the seed are never touched, and the script refuses to delete a
hospital or user whose name or email does not match what it creates.

Two parts of the audit trail cannot be removed, by design:

* `audit_logs` is the compliance ledger. Revision 003 makes it append-only with a
  database trigger, so the seed never writes to it. If a demo session produced
  ledger entries for the demo hospital, the hospital row is kept but deactivated
  rather than failing the reset.
* `audit_events` is one global SHA-256 chain. A demo entry can only be deleted
  while it is still at the tail of that chain; if real activity was appended
  after it, it is left in place and reported.

A demo login that has been used appears as an actor in `audit_logs`, and the
ledger's `ON DELETE SET NULL` cannot fire on an append-only table. Reset
deactivates those accounts and replaces their passwords instead of deleting
them, and reports how many it handled that way.

## Safety

* The script refuses to run when `ENVIRONMENT` is `production`, `staging` or
  `prod` unless `--force` is passed. Fixed demo passwords do not belong on a
  live tenant.
* Every row is addressed by a deterministic UUID derived from a fixed namespace,
  and carries the `unitycare-demo-seed/v1` marker in a text or JSON column.
  Nothing is matched by wildcard.
* Run it inside the backend container (or with the same environment) so the
  patient records are encrypted with the same `ENCRYPTION_KEY` the app reads
  them with.
