#!/usr/bin/env bash
set -e
IMAGE="mexc-rle:omega-beast"
exec docker run --rm \
  --name mexc-rle \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e FEATURE_KEY="features:live" \
  -e REGIME_KEY="regime:live" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -v /opt/mexc/regime_engine:/opt/mexc/regime_engine:ro \
  "$IMAGE"
