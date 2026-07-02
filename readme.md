# Loremind Snake — Security Architecture & Operation Guide

A terminal-based Snake game wrapped in a three-layer security stack.
License verification is **100% remote** via an AWS license server.

---

## Architecture

```
┌─────────────────────────────────────┐    ┌───────────────────────────┐
│ Client Container (snake:production)  │    │ AWS License Server         │
│                                     │    │ (13.126.61.199:9000)      │
│ ┌─ Bootstrap ──────────────────┐    │    │                           │
│ │ POST /validate               │────┼───►│ Ed25519 JWT verification   │
│ │ POST /lease                  │────┼───►│ Seat enforcement           │
│ └──────────────────────────────┘    │    │ Revocation checking        │
│                                     │    │                           │
│ ┌─ Heartbeat (every 30-120s) ─┐    │    │ POST /validate             │
│ │ POST /validate               │────┼───►│ POST /v1/tamper           │
│ └──────────────────────────────┘    │    │                           │
│                                     │    └───────────────────────────┘
 │ ┌─ Local Defense ────────────────┐ │
│ │ Anti-debug watchdog             │ │
│ │ Binary integrity self-check     │ │
│ │ Core dump blocking              │ │
│ │ Read-only FS + cap drops        │ │
│ │ Seccomp syscall filter          │ │
│ └──────────────────────────────────┘ │
└─────────────────────────────────────┘
```

## Security Stack

### Client-Side Modules (6)

| Module | Role |
|---|---|
| `security/remote_check.py` | Calls AWS server: `POST /validate`, `POST /lease`, `POST /v1/tamper`. Server URL baked in at build time via `sed` injection. |
| `security/antidebug.py` | Reads `TracerPid` from `/proc/self/status`. Background watchdog thread runs on a randomised 60–180s timer. Prevents debugger attach to patch the server call. |
| `security/integrity.py` | SHA-256 hashes all compiled `.so` files at runtime and compares against a hash baked into `integrity.so` via two-pass Cython compilation. Also detects `.py` shadow files. |
| `security/maintenance.py` | Ed25519-signed maintenance token (max 1 hour, hard-capped in code) bypasses integrity and anti-debug for IT operations. |
| `security/heartbeat.py` | Background thread re-runs remote validation + integrity checks every 30–120s. In-game spot checks run with ~30% probability per frame. Both use deferred exit (10–45s random delay) to prevent temporal correlation. |
| `security/hardening.py` | Calls `prctl(PR_SET_DUMPABLE, 0)` to block core dumps. Verifies non-root user and read-only root filesystem. |
| `security/alerting.py` | Dual-path: writes structured tamper events to local log (`/var/log/loremind/tamper.log`) and POSTs to the license server. Org IDs are SHA-256 hashed. |

### Container Hardening

| Measure | Implementation |
|---|---|
| Read-only rootfs | `read_only: true`, writes to tmpfs only |
| Capability drops | `cap_drop: [ALL]` |
| Non-root user | `user: "65534:65534"` (nobody) |
| Core dump blocking | `prctl(PR_SET_DUMPABLE, 0)` |
| Seccomp filter | 88-syscall whitelist (CIS Docker Benchmark 2.6) |
| Secrets API | License token at `/run/secrets/license_token` (not env var) |
| No privilege escalation | `no-new-privileges:true` |

### Removed Modules (Remote-Only Architecture)

The following were present in the original offline design but are **removed** because the server is now the sole authority:

| Removed | Why |
|---|---|
| `clock_guard.py` | Clock rollback can't revive expired tokens — server rejects them |
| `degradation.py` | No gradual enforcement needed — server says valid or exit |
| `license_check.py` | Ed25519 verification happens server-side now |

---

## AWS License Server

The server at `13.126.61.199:9000` runs a Flask application with flat JSON file storage.

### API Endpoints

| Endpoint | Method | Purpose |
|---|---|---|
| `/validate` | POST | Ed25519 JWT verification + revocation check |
| `/lease` | POST | Seat acquisition/renewal (180s TTL) |
| `/lease` | DELETE | Seat release |
| `/revoke` | POST | Kill-switch — revoke a token by `iat` claim |
| `/revoked` | GET | List all revoked tokens |
| `/v1/tamper` | POST | Tamper event sink |
| `/health` | GET | Health check (active leases, revoked count) |

### Server Files

Located at `/home/ubuntu/license_server/` on the AWS instance:

| File | Purpose |
|---|---|
| `server.py` | Flask app (7.5 KB) |
| `leases.json` | Active seat leases |
| `revoked.json` | Revoked token list |
| `server.log` | Access + tamper event log |
| `keys/public.pem` | Ed25519 public key for JWT verification |

---

## Deployment

### Client Deploy

```bash
docker load < snake-production.tar.gz
docker compose run --rm snake
```

### Vendor: Issuing Tokens

```bash
python3 keygen.py issue --mode PRODUCTION --portable --days 365 --seats N --org client-name > license_token.txt
```

### Vendor: Building the Image

```bash
./build/build.sh PRODUCTION
docker save snake:production | gzip > snake-production.tar.gz
```

---

## Threat Model

| Attack | Defense |
|---|---|
| Patch `remote_validate` to always return True | Anti-debug prevents debugger attach. Integrity check detects `.so` modification. |
| Run expired token | Server validates JWT expiry. No client-side override possible. |
| Exceed seat count | Server enforces `/lease` TTL (180s) + seat limit per token. |
| Revoke a client's access | Server `/revoke` by `iat`. Client heartbeat re-checks every 30-120s. |
| Clock rollback to revive token | Irrelevant — server checks its own clock. Clock guard module removed. |
| Dump process memory for secrets | `prctl(PR_SET_DUMPABLE, 0)`, read-only rootfs, cap_drop. |
| Reverse-engineer `.so` binaries | Cython strips Python annotations. Symbols are compiled to native x86_64 ELF. |
| Tamper without detection | Alerting logs locally + POSTs to server. Backlog persists across restarts on server side. |

---

## Controls

| Key | Action |
|---|---|
| `W` / `Arrow Up` | Move up |
| `S` / `Arrow Down` | Move down |
| `A` / `Arrow Left` | Move left |
| `D` / `Arrow Right` | Move right |
| `Space` | Pause / Resume |
| `Q` / `ESC` | Quit |

## Troubleshooting

| Symptom | Cause |
|---|---|
| "License token not found" | `license_token.txt` missing |
| "Remote license verification failed" | Token expired, revoked, or server unreachable |
| "License seat lease denied" | All seats in use |
| Game exits after 10-45s | Anti-debug or integrity check triggered |
