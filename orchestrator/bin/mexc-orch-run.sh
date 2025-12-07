#!/usr/bin/env bash
set -e
IMAGE="mexc-orch:omega-beast"
exec docker run --rm \
  --name mexc-orch \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e ALPHA_KEY="alpha:live" \
  -e REGIME_KEY="regime:live" \
  -e INTENT_KEY="exec:intent:live" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -v /opt/mexc/orchestrator:/opt/mexc/orchestrator:ro \
  "$IMAGE"
