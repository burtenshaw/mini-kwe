#!/bin/bash
# Prepare the exact Python runtime used by each suite in a private HF bucket.
set -euo pipefail
: "${BUCKET:?Set BUCKET to your private namespace/bucket}"
python -c 'import os,huggingface_hub as h; assert h.bucket_info(os.environ["BUCKET"]).private, "Use a private bucket"'
jobs=()
for suite in "${@:-base office automation shell}"; do
  for runtime in $suite; do
    jobs+=("$(hf jobs run -q -d --name "kwe-build-$runtime" --timeout 15m -v "hf://buckets/$BUCKET:/out:rw" python:3.13-slim -- bash -ec '
      pip install -q uv
      echo "$1" > requirements.txt
      uv pip install --target /tmp/lib -r requirements.txt
      name="$2"
      if [ "$name" = office ]; then name=office-v2; fi
      uv pip freeze --path /tmp/lib > "/out/$name.freeze"
      tar -C /tmp -czf "/out/$name.tgz" lib
    ' _ "$(cat "cloud/locks/$runtime.txt")" "$runtime")")
  done
done
for id in "${jobs[@]}"; do
  hf jobs wait "$id"
done
