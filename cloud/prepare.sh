#!/bin/bash
set -euo pipefail
: "${BUCKET:?Set BUCKET to your private namespace/bucket}"
python -c 'import os,huggingface_hub as h; assert h.bucket_info(os.environ["BUCKET"]).private, "Use a private bucket"'
jobs=()
for script in web replay; do
  jobs+=("$(hf jobs run -q -d --name "kwe-prepare-$script" --timeout 30m -v "hf://buckets/$BUCKET:/out:rw" python:3.13-slim -- python -c "$(cat cloud/prepare_$script.py)")")
done
for id in "${jobs[@]}"; do
  hf jobs wait "$id"
done
