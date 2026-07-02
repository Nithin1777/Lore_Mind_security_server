#!/usr/bin/env python3
"""
Loremind key generation and license token issuance tool.
VENDOR-SIDE ONLY — never ships to the client.

Usage:
  python keygen.py generate
      Generate a new Ed25519 keypair into keys/private.pem + keys/public.pem

  python keygen.py issue --mode STAGING --days 30 --portable
      Issue a portable license JWT (fingerprint="*") valid for 30 days

  python keygen.py issue --mode PRODUCTION --days 365 --seats 5
      Issue a node-locked license JWT for 5 seats

  python keygen.py maintenance --org acme --hours 1 --scope BYPASS_BINARY_INTEGRITY BYPASS_TRACER_PID
      Issue a signed maintenance token (max 1 hour)

  python keygen.py decode <token>
      Decode and print claims from any JWT (for debugging)
"""
import argparse
import base64
import datetime
import hashlib
import json
import os
import socket
import sys
import uuid

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

try:
    import jwt
except ImportError:
    sys.exit("Missing dependency: pip install PyJWT cryptography")

KEYS_DIR       = "keys"
PRIVATE_KEY_PATH = os.path.join(KEYS_DIR, "private.pem")
PUBLIC_KEY_PATH  = os.path.join(KEYS_DIR, "public.pem")


# ---------------------------------------------------------------------------
# Key management
# ---------------------------------------------------------------------------

def cmd_generate(args):
    os.makedirs(KEYS_DIR, exist_ok=True)
    if os.path.exists(PRIVATE_KEY_PATH) and not args.force:
        sys.exit(
            f"Keys already exist at {KEYS_DIR}/. Use --force to overwrite.\n"
            "WARNING: overwriting breaks all previously issued tokens."
        )
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    public_pem = private_key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo,
    )
    with open(PRIVATE_KEY_PATH, "wb") as f:
        f.write(private_pem)
    os.chmod(PRIVATE_KEY_PATH, 0o600)
    with open(PUBLIC_KEY_PATH, "wb") as f:
        f.write(public_pem)

    pub_b64 = base64.b64encode(public_pem).decode()
    print(f"[OK] Ed25519 keypair written to {KEYS_DIR}/")
    print(f"[OK] Public key base64 (for sed injection):\n{pub_b64}")


def _load_private_key() -> Ed25519PrivateKey:
    if not os.path.exists(PRIVATE_KEY_PATH):
        sys.exit(f"Private key not found at {PRIVATE_KEY_PATH}. Run: python keygen.py generate")
    with open(PRIVATE_KEY_PATH, "rb") as f:
        return serialization.load_pem_private_key(f.read(), password=None)


def _machine_fingerprint() -> str:
    """Same logic as security/license_check.py — must stay in sync."""
    sources: list[str] = []
    for path in ("/etc/machine-id", "/sys/class/dmi/id/product_uuid"):
        try:
            with open(path) as f:
                val = f.read().strip()
                if val:
                    sources.append(val)
        except Exception:
            pass
    try:
        mac = uuid.getnode()
        if not (mac >> 40) & 1:
            sources.append(str(mac))
    except Exception:
        pass
    try:
        sources.append(socket.gethostname())
    except Exception:
        pass
    combined = "|".join(sources) or "unknown"
    return hashlib.sha256(combined.encode()).hexdigest()


# ---------------------------------------------------------------------------
# License token issuance
# ---------------------------------------------------------------------------

def cmd_issue(args):
    private_key = _load_private_key()
    now = datetime.datetime.now(datetime.timezone.utc)
    exp = now + datetime.timedelta(days=args.days)
    iat_ts = int(now.timestamp())

    fingerprint = "*" if args.portable else _machine_fingerprint()

    payload = {
        "mode":        args.mode,
        "iat":         iat_ts,
        "exp":         exp,
        "fingerprint": fingerprint,
        "seats":       args.seats,
        "org_id":      args.org or "unset",
        "jti":         f"lic_{uuid.uuid4().hex[:12]}",
    }

    token = jwt.encode(payload, private_key, algorithm="EdDSA")
    print(token)

    # Print summary to stderr so stdout can be piped cleanly
    print(
        f"\n[INFO] mode={args.mode} | days={args.days} | seats={args.seats} | "
        f"portable={args.portable} | exp={exp.isoformat()} | iat={iat_ts}",
        file=sys.stderr,
    )
    print(f"[INFO] Save the iat ({iat_ts}) — this is your revocation handle.", file=sys.stderr)


# ---------------------------------------------------------------------------
# Maintenance token issuance
# ---------------------------------------------------------------------------

def cmd_maintenance(args):
    private_key = _load_private_key()
    now   = datetime.datetime.now(datetime.timezone.utc)
    hours = min(args.hours, 1)  # hard cap: 1 hour
    exp   = now + datetime.timedelta(hours=hours)

    payload = {
        "type":          "MAINTENANCE_TOKEN",
        "org_id":        args.org or "unset",
        "issued_at":     int(now.timestamp()),
        "expires_at":    int(exp.timestamp()),
        "scope":         args.scope,
        "authorized_by": args.authorized_by,
        "jti":           f"maint_{uuid.uuid4().hex[:12]}",
    }
    token = jwt.encode(payload, private_key, algorithm="EdDSA")
    print(token)
    print(
        f"\n[INFO] Maintenance token | scope={args.scope} | "
        f"valid until {exp.isoformat()} (max 1h)",
        file=sys.stderr,
    )


# ---------------------------------------------------------------------------
# Decode / inspect
# ---------------------------------------------------------------------------

def cmd_decode(args):
    """Decode a JWT without verifying the signature — for debugging only."""
    try:
        header  = jwt.get_unverified_header(args.token)
        payload = jwt.decode(args.token, options={"verify_signature": False})
        print("=== Header ===")
        print(json.dumps(header, indent=2))
        print("\n=== Payload ===")
        # Pretty-print timestamps
        for k in ("iat", "exp", "issued_at", "expires_at"):
            if k in payload:
                ts = payload[k]
                try:
                    payload[k] = f"{ts} ({datetime.datetime.fromtimestamp(ts, tz=datetime.timezone.utc).isoformat()})"
                except Exception:
                    pass
        print(json.dumps(payload, indent=2))
    except Exception as e:
        sys.exit(f"Failed to decode token: {e}")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Loremind license key tool")
    sub    = parser.add_subparsers(dest="command", required=True)

    # generate
    gen = sub.add_parser("generate", help="Generate Ed25519 keypair")
    gen.add_argument("--force", action="store_true", help="Overwrite existing keys")

    # issue
    iss = sub.add_parser("issue", help="Issue a license JWT")
    iss.add_argument("--mode",     required=True, choices=["DEV", "STAGING", "PRODUCTION"])
    iss.add_argument("--days",     type=int, default=30)
    iss.add_argument("--seats",    type=int, default=1)
    iss.add_argument("--portable", action="store_true", help="Set fingerprint='*' for Docker/K8s")
    iss.add_argument("--org",      default="", help="Client org identifier")

    # maintenance
    mnt = sub.add_parser("maintenance", help="Issue a maintenance bypass token (max 1h)")
    mnt.add_argument("--org",           default="")
    mnt.add_argument("--hours",         type=float, default=1.0)
    mnt.add_argument("--scope",         nargs="+",
                     default=["BYPASS_BINARY_INTEGRITY", "BYPASS_TRACER_PID"],
                     choices=["BYPASS_BINARY_INTEGRITY", "BYPASS_TRACER_PID"])
    mnt.add_argument("--authorized-by", default="support@loremind.ai")

    # decode
    dec = sub.add_parser("decode", help="Decode a JWT (no signature check)")
    dec.add_argument("token")

    args = parser.parse_args()
    {
        "generate":    cmd_generate,
        "issue":       cmd_issue,
        "maintenance": cmd_maintenance,
        "decode":      cmd_decode,
    }[args.command](args)


if __name__ == "__main__":
    main()
