#!/usr/bin/env bash
set -e
IMAGE="mexc-feature-engine:omega-beast"
exec docker run --rm \
  --name mexc-feature-engine \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e LIST_KEY="ingest:queue" \
  -e FEATURE_KEY="features:live" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/ilp" \
  -v /opt/mexc/feature_engine:/opt/mexc/feature_engine:ro \
  "$IMAGE"
