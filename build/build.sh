#!/usr/bin/env bash
# =============================================================================
# Loremind build orchestrator — DEV | STAGING | PRODUCTION
# Usage: ./build/build.sh <MODE>
# =============================================================================
set -euo pipefail

MODE="${1:?Usage: ./build/build.sh [DEV|STAGING|PRODUCTION]}"

if [[ ! "$MODE" =~ ^(DEV|STAGING|PRODUCTION)$ ]]; then
    echo "ERROR: Invalid mode '$MODE'. Must be DEV, STAGING, or PRODUCTION."
    exit 1
fi

echo "==> Building snake in $MODE mode"

# ─── DEV: no security, no key required ───────────────────────────────────────
if [[ "$MODE" == "DEV" ]]; then
    docker build \
        --target dev \
        -t snake:dev \
        -f Dockerfile \
        .
    echo ""
    echo "==> Done. Run with:"
    echo "    docker run -it --rm snake:dev"
    exit 0
fi

# ─── STAGING / PRODUCTION: public key required ────────────────────────────────
if [[ ! -f "keys/public.pem" ]]; then
    echo "ERROR: keys/public.pem not found."
    echo "       Run: python keygen.py generate"
    exit 1
fi

# base64-encode the public key for sed injection inside Docker
# -w0 prevents line wrapping (GNU base64); -b0 is the macOS equivalent
PUB_KEY_B64=$(base64 -w0 keys/public.pem 2>/dev/null || base64 -b0 keys/public.pem)

# ─── STAGING ─────────────────────────────────────────────────────────────────
if [[ "$MODE" == "STAGING" ]]; then
    docker build \
        --target staging \
        --build-arg BUILD_MODE=STAGING \
        --build-arg PUB_KEY_B64="$PUB_KEY_B64" \
        --build-arg LICENSE_SERVER_URL="${LICENSE_SERVER_URL:-http://13.126.61.199:9000}" \
        -t snake:staging \
        -f Dockerfile \
        .
    echo ""
    echo "==> Done."
    echo "    To run:"
    echo "    1. python keygen.py issue --mode STAGING --portable --days 7 > license_token.txt"
    echo "    2. docker run -it --rm -v \$(pwd)/license_token.txt:/run/secrets/license_token:ro snake:staging"
    exit 0
fi

# ─── PRODUCTION ──────────────────────────────────────────────────────────────
if [[ "$MODE" == "PRODUCTION" ]]; then
    echo "==> Starting Cython compilation (this takes 1-3 minutes)..."
    docker build \
        --target production \
        --build-arg BUILD_MODE=PRODUCTION \
        --build-arg PUB_KEY_B64="$PUB_KEY_B64" \
        --build-arg LICENSE_SERVER_URL="${LICENSE_SERVER_URL:-http://13.126.61.199:9000}" \
        -t snake:production \
        -f Dockerfile \
        .

    # Verify no .py source in the image (except security/__init__.py)
    echo "==> Verifying: no .py source files in production image..."
    LEAKED=$(docker run --rm snake:production bash -c \
        "find /app -name '*.py' ! -path '/app/security/__init__.py' 2>/dev/null" || true)
    if [[ -n "$LEAKED" ]]; then
        echo "WARNING: Python source files found in PRODUCTION image:"
        echo "$LEAKED"
        exit 1
    fi
    echo "    OK — no .py source found (snake.py and security/*.py all compiled to .so)"

    echo ""
    echo "==> Done. To run:"
    echo "    1. python keygen.py issue --mode PRODUCTION --portable --days 365 > license_token.txt"
    echo "    2. docker compose -f docker-compose.production.yml up"
fi
