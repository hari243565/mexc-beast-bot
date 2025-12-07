#!/usr/bin/env bash
set -e
IMAGE="mexc-smr:omega-beast"
exec docker run --rm \
  --name mexc-smr \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e INTENT_KEY="exec:intent:live" \
  -e ORDER_KEY="strategy:orders" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -e SMR_MIN_CONF="0.6" \
  -e SMR_MAX_SZ="0.4" \
  -e SMR_MID_WIN="20" \
  -e SMR_SPREAD_THRESH="0.0004" \
  -e SMR_Z="1.2" \
  -v /opt/mexc/strategies/spread_mean_reverter:/opt/mexc/strategies/spread_mean_reverter:ro \
  "$IMAGE"
