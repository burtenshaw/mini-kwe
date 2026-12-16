#!/bin/bash
set -euo pipefail
: "${BUCKET:?Set BUCKET to your private namespace/bucket}"
python -c 'import os,huggingface_hub as h; assert h.bucket_info(os.environ["BUCKET"]).private, "Use a private bucket"'
id="$(hf jobs run -q -d --name kwe-prepare-next --timeout 30m -v "hf://buckets/$BUCKET:/out:rw" python:3.13-slim -- bash -ec '
  apt-get update -qq
  apt-get install -qq -y --no-install-recommends unzip
  cd /tmp
  python -c "$@"
' _ "$(cat cloud/prepare_next.py)" "$@")"
echo "$id"
hf jobs wait "$id"
hf jobs logs "$id"
