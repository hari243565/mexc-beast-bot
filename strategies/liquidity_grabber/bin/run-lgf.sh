#!/usr/bin/env bash
set -e
IMAGE="mexc-lgf:omega-beast"
exec docker run --rm \
  --name mexc-lgf \
  --network host \
  --user 1000:1000 \
  -e REDIS_URL="redis://127.0.0.1:6379/0" \
  -e INTENT_KEY="exec:intent:live" \
  -e ORDER_KEY="strategy:orders" \
  -e QDB_ILP_HTTP="http://127.0.0.1:9000/write" \
  -e LGF_MIN_CONF="0.8" \
  -e LGF_MAX_SZ="0.7" \
  -e LGF_OFI_THRESH="0.8" \
  -e LGF_IMB_THRESH="0.55" \
  -e LGF_BW="25" \
  -v /opt/mexc/strategies/liquidity_grabber:/opt/mexc/strategies/liquidity_grabber:ro \
  "$IMAGE"
