#!/usr/bin/env bash
set -e
IMAGE="mexc-mae:omega-beast"
exec docker run --rm \
  --name mexc-mae \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e FEATURE_KEY="features:live" \
  -e ALPHA_KEY="alpha:live" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -v /opt/mexc/micro_alpha_engine:/opt/mexc/micro_alpha_engine:ro \
  "$IMAGE"
