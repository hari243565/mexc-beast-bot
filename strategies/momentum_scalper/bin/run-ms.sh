#!/usr/bin/env bash
set -e
IMAGE="mexc-ms:omega-beast"
exec docker run --rm \
  --name mexc-ms \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e INTENT_KEY="exec:intent:live" \
  -e ORDER_KEY="strategy:orders" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -e MS_MIN_CONF="0.5" \
  -e MS_MAX_SZ="0.5" \
  -v /opt/mexc/strategies/momentum_scalper:/opt/mexc/strategies/momentum_scalper:ro \
  "$IMAGE"
