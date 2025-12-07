#!/usr/bin/env python3
"""
Liquidity Grabber / Whale-Follower Strategy (LGF)
- Identifies OFI bursts, microprice jumps, liquidity gaps
- Follows whales when orderflow pressure is dominant
- Emits high-conviction orders to strategy:orders
- ZERO real trading — only intents for Execution Engine
"""
import os, json, asyncio, time, math, statistics
import aiohttp
import redis.asyncio as aioredis
from schema import IntentIn, OrderOut

REDIS_URL = os.getenv("REDIS_URL","redis://127.0.0.1:6379/0")
INTENT_KEY = os.getenv("INTENT_KEY","exec:intent:live")
ORDER_KEY = os.getenv("ORDER_KEY","strategy:orders")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP","http://127.0.0.1:9000/write")

PAUSE_FILE = "/opt/mexc/LGF_PAUSE"

# Tunables
MIN_CONF = float(os.getenv("LGF_MIN_CONF","0.8"))
MAX_SZ = float(os.getenv("LGF_MAX_SZ","0.7"))
OFI_THRESH = float(os.getenv("LGF_OFI_THRESH","0.8"))
IMB_THRESH = float(os.getenv("LGF_IMB_THRESH","0.55"))
BURST_WINDOW = int(os.getenv("LGF_BW","25"))

ofi_hist = {}
imb_hist = {}

async def write_ilp(session, sym, side, size, conf, ts):
    line = f"mexc_orders,symbol={sym},strategy=liquidity_grabber side={side},size={size},conf={conf} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as r:
            await r.text()
    except Exception as e:
        print("LGF ILP failed", e, flush=True)

async def main():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    print("LGF started", flush=True)
    while True:
        if os.path.exists(PAUSE_FILE):
            print("LGF paused by file", PAUSE_FILE, flush=True)
            await asyncio.sleep(1.0)
            continue

        try:
            item = await r.brpop(INTENT_KEY, timeout=5)
            if not item:
                await asyncio.sleep(0.001)
                continue

            _, payload = item

            try:
                j = json.loads(payload)
                intent = IntentIn.model_validate(j)
            except Exception:
                await r.rpush("intent:dead", payload)
                continue

            if intent.side == 0:
                continue
            if abs(intent.confidence) < MIN_CONF:
                continue

            sym = intent.symbol
            ts = intent.ts

            # Extract OFI / imbalance from reason string if present
            # Expected patterns from MAE/RLE: "...ofi=0.23,imb=0.61..."
            reason = intent.reason or ""
            ofi = None
            imb = None
            try:
                for part in reason.split("|"):
                    if "ofi=" in part:
                        ofi = float(part.split("ofi=")[-1])
                    if "imb=" in part:
                        imb = float(part.split("imb=")[-1])
            except:
                pass

            # Maintain short-history rolling windows
            if sym not in ofi_hist: ofi_hist[sym] = []
            if sym not in imb_hist: imb_hist[sym] = []

            if ofi is not None:
                ofi_hist[sym].append(ofi)
            if imb is not None:
                imb_hist[sym].append(imb)

            # truncate history
            if len(ofi_hist[sym]) > BURST_WINDOW*2:
                ofi_hist[sym] = ofi_hist[sym][-BURST_WINDOW*2:]
            if len(imb_hist[sym]) > BURST_WINDOW*2:
                imb_hist[sym] = imb_hist[sym][-BURST_WINDOW*2:]

            # need enough history
            if len(ofi_hist[sym]) < BURST_WINDOW:
                continue

            # Detect OFI burst (whale footprint)
            window_ofi = ofi_hist[sym][-BURST_WINDOW:]
            mean_ofi = statistics.mean(window_ofi)
            if abs(mean_ofi) < OFI_THRESH:
                continue

            # imbalance confirmation
            if imb is None or abs(imb) < IMB_THRESH:
                continue

            # Whale direction from OFI sign
            whale_side = 1 if mean_ofi > 0 else -1

            # Final side = whale direction
            side = whale_side

            # Size based on confidence & OFI magnitude
            size = min(MAX_SZ, abs(intent.size) * (min(1.0, abs(mean_ofi))))

            conf = min(1.0, abs(intent.confidence))

            order = OrderOut(
                symbol=sym, ts=ts, side=side, size=size,
                limit_price=intent.price_hint,
                confidence=float(conf)
            )

            # Push to strategy:orders
            try:
                await r.rpush(ORDER_KEY, order.model_dump_json())
            except Exception as e:
                print("LGF redis push failed", e, flush=True)

            # Persist
            asyncio.create_task(write_ilp(sess, sym, side, size, conf, ts))

        except Exception as e:
            print("LGF loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
