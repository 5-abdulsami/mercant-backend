#!/usr/bin/env bash
# Build one zip per Lambda (Linux x86_64 wheels) into dist/lambdas/<name>.zip.
# Each zip contains the shared `app` domain package + that Lambda's handler: Lambdas reuse the
# same domain code as the API (modular monolith), they are not separate services.
# Infrastructure (functions, roles, triggers) is created by mercant-infra; CI only uploads zips.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=dist/lambdas
rm -rf "$OUT" && mkdir -p "$OUT"
uv export --frozen --no-dev --group lambdas --no-hashes --no-emit-project > "$OUT/requirements.txt"
for fn in image_resize notifications nightly_rollup scheduled_cleanup; do
  build="$OUT/build-$fn"
  mkdir -p "$build/lambdas/$fn"
  uv pip install --quiet --target "$build" --python-platform x86_64-manylinux2014 \
    --python-version 3.12 --only-binary=:all: -r "$OUT/requirements.txt"
  cp -r app "$build/app"
  cp lambdas/__init__.py "$build/lambdas/"
  cp lambdas/$fn/*.py "$build/lambdas/$fn/"
  find "$build" -name "__pycache__" -type d -prune -exec rm -rf {} +
  (cd "$build" && python -c "import shutil; shutil.make_archive('../$fn', 'zip', '.')")
  rm -rf "$build"
  echo "built $OUT/$fn.zip (handler: lambdas.$fn.handler.handler)"
done
