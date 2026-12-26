#!/usr/bin/env bash
# Runs the same checks as .github/workflows/ci.yml, locally.
# Use it when GitHub Actions is unavailable, and before every push:
#   ./scripts/ci.sh            # lint + tests + wheel
#   ./scripts/ci.sh --fast     # lint + tests without Spark
#   ./scripts/ci.sh --full     # also Delta + Sedona integration (downloads jars once)
# Editor tests run against PostGIS when OBM_TEST_PG_DSN is set (docker compose up -d postgis).
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3}
MARK=()
[[ "${1:-}" == "--fast" ]] && MARK=(-m "not spark")
if [[ "${1:-}" == "--full" ]]; then
  OBM_SPARK_PACKAGES=$($PY -c "from open_bricks_map.spark import LOCAL_PACKAGES as p; print(p)")
  export OBM_SPARK_PACKAGES
fi

echo "== lint =="
$PY -m ruff check .
$PY -m ruff format --check .

echo "== test =="
[[ -z "${OBM_TEST_PG_DSN:-}" ]] && echo "(OBM_TEST_PG_DSN not set: PostGIS editor tests will be skipped)"
$PY -m pytest -q "${MARK[@]}"

echo "== bundle (wheel) =="
rm -rf dist
$PY -m pip wheel -q --no-deps -w dist .
ls dist/*.whl

echo "OK: all checks passed ($(git rev-parse --short HEAD 2>/dev/null || echo 'no git'))"
