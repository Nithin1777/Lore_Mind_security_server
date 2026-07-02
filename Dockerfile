# =============================================================================
# Multi-target Dockerfile for Loremind Snake (security architecture test)
# =============================================================================
# Targets:
#   dev            — Python source, no security. Fast inner-loop.
#   staging        — Python source + full security stack (no Cython compile wait).
#   cython-builder — compiles security/ to .so (two-pass: hash baked into integrity.so)
#   production     — Cython-compiled .so + full security + container hardening.
#
# Build context: REPO ROOT
#   docker build --target dev        -t snake:dev        .
#   docker build --target staging    -t snake:staging    --build-arg PUB_KEY_B64=... .
#   docker build --target production -t snake:production --build-arg PUB_KEY_B64=... .
# =============================================================================

# ─────────────────────────────────────────────────────────────────────────────
# Stage: deps — shared pip layer, only rebuilds when requirements.txt changes
#
# Pinned to bookworm (Debian 12). The bare python:3.12-slim tag now resolves to
# trixie (Debian 13), whose gcc-14 toolchain pulls ~279MB of sanitizer libs and
# OOM-kills the Cython build. Bookworm's gcc-12 is ~60MB. Pinning here keeps the
# entire stage chain (deps → patched → cython-builder → production) on one base.
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim-bookworm AS deps
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt


# ─────────────────────────────────────────────────────────────────────────────
# Target: dev — zero security, Python source, instant rebuilds
# ─────────────────────────────────────────────────────────────────────────────
FROM deps AS dev
WORKDIR /app
COPY snake.py /app/snake.py
RUN touch /app/snake_highscore.txt
ENV TERM=xterm-256color
CMD ["python", "snake.py"]


# ─────────────────────────────────────────────────────────────────────────────
# Stage: patched — sed injection of BUILD_MODE + public key before compilation
# ─────────────────────────────────────────────────────────────────────────────
FROM deps AS patched

ARG BUILD_MODE=STAGING
ARG PUB_KEY_B64
ARG LICENSE_SERVER_URL

WORKDIR /app
COPY snake.py   /app/snake.py
COPY security/  /app/security/

# Inject BUILD_MODE — cannot be overridden at runtime via env var
RUN sed -i "s/^BUILD_MODE = .*/BUILD_MODE = \"${BUILD_MODE}\"/" /app/snake.py

# Inject Ed25519 public key BEFORE Cython compilation so it's baked into the .so
# (maintenance.py uses the same public key for verifying maintenance tokens)
RUN sed -i "s|_PUB_KEY_B64 = .*|_PUB_KEY_B64 = \"${PUB_KEY_B64}\"|" \
        /app/security/maintenance.py

# Inject license server URL into remote_check.py
RUN sed -i "s|_LICENSE_SERVER_URL = .*|_LICENSE_SERVER_URL = \"${LICENSE_SERVER_URL}\"|" \
        /app/security/remote_check.py


# ─────────────────────────────────────────────────────────────────────────────
# Target: staging — full runtime security, Python source (no Cython wait)
# docker exec is allowed here for debugging. No Layer 3 hardening enforcement.
# ─────────────────────────────────────────────────────────────────────────────
FROM patched AS staging
RUN useradd --no-create-home --shell /bin/false appuser
USER appuser
ENV TERM=xterm-256color
CMD ["python", "snake.py"]


# ─────────────────────────────────────────────────────────────────────────────
# Stage: cython-builder — full compilation
#   Compiles: snake.py        → snake.so      (entry point, obfuscated)
#             security/*.py   → .so           (the actual IP)
#   Removes:  all .py source that has a .so counterpart
#
# Two-pass strategy so integrity hash is baked into integrity.so itself:
#   Pass 1 — compile snake.py + all security/*.py EXCEPT integrity.py
#   Compute — SHA-256 over every .so produced in Pass 1
#   Inject  — sed writes the computed hash into integrity.py _KNOWN_HASH
#   Pass 2  — compile integrity.py → integrity.so with real hash baked in
# ─────────────────────────────────────────────────────────────────────────────
# Inherits from `patched` — so /app/snake.py and /app/security/ (already sed-injected
# with BUILD_MODE + public key) are present. Base is bookworm via the deps chain.
FROM patched AS cython-builder

RUN apt-get update -qq \
 && apt-get install -y --no-install-recommends gcc python3-dev \
 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir cython setuptools

WORKDIR /app

# Copy two-pass compilation script and run it
COPY build/compile.py /tmp/compile.py

# ---- Two-pass Cython compilation + source deletion ----
# Pass 1: compile snake.py + all security/*.py EXCEPT integrity.py
# Compute: SHA-256 over every .so produced in Pass 1
# Inject:  sed writes the computed hash into integrity.py _KNOWN_HASH
# Pass 2: compile integrity.py -> integrity.so with real hash baked in
# Clean:  delete all .py source, .c intermediates, __pycache__, build dirs
RUN python3 /tmp/compile.py


# ─────────────────────────────────────────────────────────────────────────────
# Target: production — slim runtime, compiled .so security, full hardening
# ─────────────────────────────────────────────────────────────────────────────
FROM deps AS production

WORKDIR /app

# Only compiled security/ comes from builder — no .py source, no .c, no build/
COPY --from=cython-builder /app/security/ /app/security/
# snake.so (compiled entry point) — no .py source in the final image
COPY --from=cython-builder /app/snake*.so  /app/

RUN mkdir -p /var/lib/loremind /var/log/loremind \
 && chown 65534:65534 /var/lib/loremind /var/log/loremind \
 && touch /app/snake_highscore.txt \
 && chown 65534:65534 /app/snake_highscore.txt

USER 65534:65534
ENV TERM=xterm-256color
# snake.py compiled to .so — call main() directly (python -m fails on compiled modules)
CMD ["python", "-c", "import snake; snake.main()"]
