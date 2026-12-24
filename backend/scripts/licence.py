#!/usr/bin/env python3
"""Operator CLI for UnityCare licences. Runs offline; it never calls the network.

    # 1. once: create the signing key. Keep the private key off the servers.
    python scripts/licence.py keygen --private-key licence-key.pem

    # 2. at the customer site: print the deployment fingerprint to send back
    python scripts/licence.py fingerprint --database-url postgresql+asyncpg://...

    # 3. issue the licence for that deployment
    python scripts/licence.py issue --private-key licence-key.pem \
        --customer "Al Salama Group" --hospital "Al Salama Alexandria" \
        --edition institutional --beds 200 --sites 1 --years 1 \
        --fingerprint sha256:... --out al-salama.licence

    # 4. check a file before sending it
    python scripts/licence.py verify --public-key <base64> --licence al-salama.licence

The public key printed by keygen goes into LICENCE_PUBLIC_KEY on the deployment.
"""

import argparse
import asyncio
import json
import os
import sys
import uuid
from datetime import date
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.config import settings
from app.models.licensing import DeploymentIdentity
from app.services.licensing import (
    evaluate,
    public_key_to_base64,
    sign_payload,
    validate_payload,
    verify_envelope,
)


def cmd_keygen(args) -> int:
    private_key = Ed25519PrivateKey.generate()
    private_bytes = private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    path = Path(args.private_key)
    path.write_bytes(private_bytes)
    os.chmod(path, 0o600)
    public_b64 = public_key_to_base64(private_key)
    if args.public_key_out:
        Path(args.public_key_out).write_text(public_b64 + "\n", encoding="utf-8")
    print(f"private key written to {path} (keep it off every server)")
    print("set this on the deployment:")
    print(f"  LICENCE_PUBLIC_KEY={public_b64}")
    return 0


def cmd_issue(args) -> int:
    key_bytes = Path(args.private_key).read_bytes()
    private_key = serialization.load_pem_private_key(key_bytes, password=None)
    if not isinstance(private_key, Ed25519PrivateKey):
        print("error: private key is not an Ed25519 key", file=sys.stderr)
        return 2

    issued = date.fromisoformat(args.issued) if args.issued else date.today()
    if args.expires:
        expires = date.fromisoformat(args.expires)
    else:
        expires = issued.replace(year=issued.year + args.years)
    if expires <= issued:
        print("error: expiry must be after the issue date", file=sys.stderr)
        return 2

    payload = {
        "licence_id": args.licence_id or f"UCH-{issued.year}-{uuid.uuid4().hex[:6].upper()}",
        "customer": args.customer,
        "hospital": args.hospital,
        "edition": args.edition,
        "beds": int(args.beds),
        "sites": int(args.sites),
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
        "fingerprint": args.fingerprint,
    }
    if args.notes:
        payload["notes"] = args.notes
    try:
        validate_payload(payload)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    envelope = sign_payload(payload, private_key)
    out = Path(args.out)
    out.write_text(json.dumps(envelope, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"licence written to {out}")
    print(f"  {payload['licence_id']}  {payload['customer']} / {payload['hospital']}")
    print(f"  {payload['edition']}, {payload['beds']} beds, {payload['sites']} site(s)")
    print(f"  valid {payload['issued_at']} to {payload['expires_at']}")
    print(f"  bound to {payload['fingerprint']}")
    return 0


def cmd_verify(args) -> int:
    envelope = json.loads(Path(args.licence).read_text(encoding="utf-8"))
    result = verify_envelope(envelope, args.public_key, settings)
    if not hasattr(result, "state"):
        payload = result
        fingerprint = args.fingerprint or payload["fingerprint"]
        result = evaluate(payload, fingerprint=fingerprint, settings=settings)
    print(f"state: {result.state}")
    print(f"allowed: {result.allowed}")
    if result.days_remaining is not None:
        print(f"days remaining: {result.days_remaining}")
    print(f"en: {result.message_en}")
    print(f"ar: {result.message_ar}")
    return 0 if result.allowed else 1


def cmd_inspect(args) -> int:
    envelope = json.loads(Path(args.licence).read_text(encoding="utf-8"))
    print(json.dumps(envelope.get("payload", envelope), indent=2, ensure_ascii=False))
    print(f"key_id: {envelope.get('key_id')}")
    return 0


def cmd_fingerprint(args) -> int:
    return asyncio.run(_fingerprint(args))


async def _fingerprint(args) -> int:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    from app.services.licensing import deployment_fingerprint, host_identity

    url = args.database_url or settings.database_url
    if url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(DeploymentIdentity.__table__.create, checkfirst=True)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as db:
            fingerprint = await deployment_fingerprint(db)
            await db.commit()
    finally:
        await engine.dispose()
    print(fingerprint)
    print(f"platform: {host_identity()[0]}", file=sys.stderr)
    print("send this to the person issuing the licence.", file=sys.stderr)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="UnityCare offline licence tooling")
    sub = parser.add_subparsers(dest="command", required=True)

    keygen = sub.add_parser("keygen", help="generate an Ed25519 signing key pair")
    keygen.add_argument("--private-key", required=True, help="path to write the private key (PEM)")
    keygen.add_argument("--public-key-out", help="optional path to write the base64 public key")
    keygen.set_defaults(func=cmd_keygen)

    issue = sub.add_parser("issue", help="sign a licence file for one deployment")
    issue.add_argument("--private-key", required=True)
    issue.add_argument("--customer", required=True)
    issue.add_argument("--hospital", required=True)
    issue.add_argument("--edition", default="institutional", choices=("pilot", "solo", "team", "institutional"))
    issue.add_argument("--beds", default=0, help="licensed beds (0 means not limited)")
    issue.add_argument("--sites", default=1, help="number of hospitals/sites this licence covers")
    issue.add_argument("--issued", help="issue date, YYYY-MM-DD (default today)")
    issue.add_argument("--expires", help="expiry date, YYYY-MM-DD")
    issue.add_argument("--years", type=int, default=1, help="term in years when --expires is omitted")
    issue.add_argument("--fingerprint", required=True, help="deployment fingerprint from the customer site")
    issue.add_argument("--licence-id", help="licence reference (default generated)")
    issue.add_argument("--notes")
    issue.add_argument("--out", required=True, help="path to write the .licence file")
    issue.set_defaults(func=cmd_issue)

    verify = sub.add_parser("verify", help="verify a licence file before sending it")
    verify.add_argument("--public-key", required=True, help="base64 Ed25519 public key")
    verify.add_argument("--licence", required=True)
    verify.add_argument("--fingerprint", help="check the binding against this fingerprint instead")
    verify.set_defaults(func=cmd_verify)

    inspect = sub.add_parser("inspect", help="print a licence payload without verifying it")
    inspect.add_argument("--licence", required=True)
    inspect.set_defaults(func=cmd_inspect)

    fingerprint = sub.add_parser("fingerprint", help="print this deployment's fingerprint")
    fingerprint.add_argument("--database-url", help="defaults to DATABASE_URL")
    fingerprint.set_defaults(func=cmd_fingerprint)

    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
