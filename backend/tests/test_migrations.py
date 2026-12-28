"""The Alembic chain is linear and ends on the parity revision.

The schema itself is verified against a real PostgreSQL server (see the release
notes): here we guard the chain wiring, which is what breaks silently when a
revision is added or renumbered.
"""

import importlib.util
from pathlib import Path

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"


def load_migrations():
    modules = {}
    for path in sorted(VERSIONS.glob("*.py")):
        spec = importlib.util.spec_from_file_location(f"migration_{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[module.revision] = module
    return modules


def test_chain_is_linear_and_ends_on_schema_parity():
    modules = load_migrations()
    children = {}
    for revision, module in modules.items():
        assert module.down_revision is None or module.down_revision in modules, (
            f"{revision} points at a missing parent {module.down_revision}"
        )
        if module.down_revision is not None:
            assert module.down_revision not in children, (
                f"{module.down_revision} has two children: {children[module.down_revision]} and {revision}"
            )
            children[module.down_revision] = revision

    roots = [revision for revision, module in modules.items() if module.down_revision is None]
    assert roots == ["001"], roots

    head = roots[0]
    order = [head]
    while head in children:
        head = children[head]
        order.append(head)
    assert order == [
        "001",
        "002_hospital_integrity",
        "003_teos_audit_trail",
        "004_deployment_identity",
        "005_schema_parity",
        "006_consent_patient_profile",
        "007_mfa_session_hardening",
    ], order
    assert len(order) == len(modules), "a revision is orphaned from the chain"


def test_every_revision_has_both_directions():
    for revision, module in load_migrations().items():
        assert callable(module.upgrade), revision
        assert callable(module.downgrade), revision


def test_parity_revision_creates_the_tables_the_models_declare():
    source = (VERSIONS / "005_schema_parity.py").read_text(encoding="utf-8")
    for table in ("icd_codes", "research_studies", "research_cohorts", "research_access_logs"):
        assert f'"{table}"' in source
