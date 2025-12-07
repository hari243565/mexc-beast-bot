#!/usr/bin/env python3
import os, json, asyncio, time, math
import aiohttp
import redis.asyncio as aioredis
from schema import IntentIn, OrderOut

REDIS_URL = os.getenv("REDIS_URL","redis://127.0.0.1:6379/0")
INTENT_KEY = os.getenv("INTENT_KEY","exec:intent:live")
ORDER_KEY = os.getenv("ORDER_KEY","strategy:orders")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP","http://127.0.0.1:9000/write")
MIN_CONF = float(os.getenv("MS_MIN_CONF","0.5"))
MAX_PER_ORDER = float(os.getenv("MS_MAX_SZ","0.5"))
PAUSE_FILE = "/opt/mexc/MS_PAUSE"

async def write_ilp(session, sym, side, size, conf, ts):
    line = f"mexc_orders,symbol={sym},strategy=momentum_scalper side={side},size={size},conf={conf} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as r:
            await r.text()
    except Exception as e:
        print("Order ILP failed", e, flush=True)

async def main():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    print("Momentum Scalper started", flush=True)
    while True:
        if os.path.exists(PAUSE_FILE):
            print("MS paused by file", PAUSE_FILE, flush=True)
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
            # strategy gating logic
            if intent.side == 0:
                continue
            if abs(intent.confidence) < MIN_CONF:
                # too weak
                continue
            # simple anti-flash: limit size
            size = min(abs(intent.size), MAX_PER_ORDER)
            side = 1 if intent.side > 0 else -1
            # price_hint use if provided; else None (execution decides)
            limit_price = intent.price_hint
            order = OrderOut(symbol=intent.symbol, ts=intent.ts, side=side, size=size, limit_price=limit_price, confidence=float(intent.confidence))
            # push order intent to strategy:orders
            try:
                await r.rpush(ORDER_KEY, order.model_dump_json())
            except Exception as e:
                print("redis push order failed", e, flush=True)
            # persist for audit
            asyncio.create_task(write_ilp(sess, order.symbol, order.side, order.size, order.confidence, order.ts))
        except Exception as e:
            print("MS loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
