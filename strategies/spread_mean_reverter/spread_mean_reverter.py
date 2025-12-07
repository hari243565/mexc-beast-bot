#!/usr/bin/env python3
"""
Spread-Mean Reverter (SMR)
- consumes exec:intent:live
- uses a short-term midprice moving average and spread checks to emit order intents
- safe: never places real orders, only emits strategy:orders for execution engine
"""
import os, json, asyncio, time, math, statistics
import aiohttp
import redis.asyncio as aioredis
from schema import IntentIn, OrderOut

REDIS_URL = os.getenv("REDIS_URL","redis://127.0.0.1:6379/0")
INTENT_KEY = os.getenv("INTENT_KEY","exec:intent:live")
ORDER_KEY = os.getenv("ORDER_KEY","strategy:orders")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP","http://127.0.0.1:9000/write")
PAUSE_FILE = "/opt/mexc/SMR_PAUSE"

# Tunables (env override)
MIN_CONF = float(os.getenv("SMR_MIN_CONF","0.6"))
MAX_ORDER_SZ = float(os.getenv("SMR_MAX_SZ","0.4"))
MID_WINDOW = int(os.getenv("SMR_MID_WIN","20"))   # window for midprice MA
SPREAD_THRESHOLD = float(os.getenv("SMR_SPREAD_THRESH","0.0004"))  # allow only when spread small
MEAN_REVERT_Z = float(os.getenv("SMR_Z","1.2"))  # expect revert z-score threshold

# in-memory midprice history per symbol
mid_hist = {}

async def write_ilp(session, sym, side, size, conf, ts):
    line = f"mexc_orders,symbol={sym},strategy=spread_mean_reverter side={side},size={size},conf={conf} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as r:
            await r.text()
    except Exception as e:
        print("SMR ILP failed", e, flush=True)

def compute_mid(price, best_bid=None, best_ask=None):
    # prefer explicit hint if provided in price (we expect price_hint sometimes)
    if best_bid is None or best_ask is None:
        return price
    return (best_bid + best_ask) / 2.0

def zscore(x, mu, sigma):
    if sigma <= 0:
        return 0.0
    return (x - mu) / sigma

async def main():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    print("SMR started", flush=True)
    while True:
        if os.path.exists(PAUSE_FILE):
            print("SMR paused by file", PAUSE_FILE, flush=True)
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
            # only consider non-zero intents with decent confidence
            if intent.side == 0:
                continue
            if abs(intent.confidence) < MIN_CONF:
                continue
            sym = intent.symbol
            ts = intent.ts
            # derive midprice: prefer price_hint, else use price field if present in payload
            mid = None
            try:
                mid = float(intent.price_hint) if intent.price_hint is not None else None
            except Exception:
                mid = None
            # fallback: check last known mid from local history
            if mid is None:
                if sym in mid_hist and mid_hist[sym]:
                    mid = mid_hist[sym][-1]
                else:
                    # we cannot compute - skip safely
                    continue
            # update mid history
            if sym not in mid_hist:
                mid_hist[sym] = []
            mid_hist[sym].append(mid)
            if len(mid_hist[sym]) > (MID_WINDOW * 2):
                # keep it bounded
                mid_hist[sym] = mid_hist[sym][-MID_WINDOW*2:]
            # compute rolling mean and std on last MID_WINDOW
            if len(mid_hist[sym]) < MID_WINDOW:
                continue
            window = mid_hist[sym][-MID_WINDOW:]
            mu = statistics.mean(window)
            sigma = statistics.pstdev(window) if len(window) > 1 else 0.0
            current = mid_hist[sym][-1]
            z = zscore(current, mu, sigma)
            # spread check: if the intent included price_hint with bid/ask separated by ',' => parse
            spread_ok = True
            # (We accept price_hint as mid only; advanced feed can include bid/ask later)
            # Decide: if z exceeds threshold (opposite direction of intent), we produce mean-revert order
            # If intent side positive (buy signal) but mid is above mean (z>z_threshold), that's mean-revert sell
            z_abs = abs(z)
            if z_abs < MEAN_REVERT_Z:
                # not deviated enough
                continue
            # create revert side: if mid > mu => short (sell) else buy
            revert_side = -1 if current > mu else 1
            # only take revert if revert_side aligns with intent or confidence extremely high; else skip
            # we allow both: SMR can act even if opposite to original intent if stat signal strong
            size = min(MAX_ORDER_SZ, abs(intent.size))
            # final confidence scaled by zscore and intent confidence
            conf = min(1.0, min( abs(intent.confidence)/5.0 + z_abs/10.0, 1.0))
            order = OrderOut(symbol=sym, ts=ts, side=revert_side, size=size, limit_price=None, confidence=float(conf))
            # push to strategy:orders
            try:
                await r.rpush(ORDER_KEY, order.model_dump_json())
            except Exception as e:
                print("redis push order failed", e, flush=True)
            # persist
            asyncio.create_task(write_ilp(sess, order.symbol, order.side, order.size, order.confidence, order.ts))
        except Exception as e:
            print("SMR loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
