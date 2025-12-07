#!/usr/bin/env python3
"""
Minimal Redis-live Feature Engine (FE)
- Consumes JSON ticks from Redis list (ingest:queue) via BRPOP
- Maintains tiny in-memory micro-windows per symbol (50ms,100ms,250ms)
- Emits feature vectors to Redis list features:live and writes ILP lines to QuestDB HTTP /write-like endpoint via simple POST
"""
import asyncio, json, os, time, math, aiohttp, statistics
import redis.asyncio as aioredis
from collections import deque, defaultdict

REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
LIST_KEY = os.getenv("LIST_KEY", "ingest:queue")
FEATURE_KEY = os.getenv("FEATURE_KEY", "features:live")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP", "http://127.0.0.1:9000/ilp")  # QuestDB ILP HTTP endpoint (we will accept /ilp)

# Micro-window durations in seconds
WINDOWS = [0.05, 0.1, 0.25]

class MicroWindow:
    def __init__(self, span):
        self.span = span
        self.deque = deque()  # list of (ts, price, size, side)
    def push(self, ts, price, size, side):
        self.deque.append((ts, price, size, side))
        cutoff = ts - self.span
        while self.deque and self.deque[0][0] < cutoff:
            self.deque.popleft()
    def snapshot(self):
        if not self.deque:
            return {}
        prices = [p for (_,p,_,_) in self.deque]
        sizes = [s for (_,_,s,_) in self.deque]
        sides = [sd for (_,_,_,sd) in self.deque]
        return {
            "count": len(self.deque),
            "price_mean": sum(prices)/len(prices),
            "price_std": statistics.pstdev(prices) if len(prices)>1 else 0.0,
            "volume": sum(sizes),
            "buy_volume": sum(s for (t,p,s,sd) in self.deque if sd==1),
            "sell_volume": sum(s for (t,p,s,sd) in self.deque if sd==-1)
        }

async def write_to_questdb(session, line):
    try:
        # QuestDB ILP over /ilp is acceptable; adjust if your QuestDB uses a different path
        async with session.post(QDB_ILP_HTTP, data=line, timeout=2) as resp:
            await resp.text()
    except Exception:
        # swallow errors; we log via print which systemd captures; consider a local retry queue
        print("QDB write failed", flush=True)

async def fe_loop():
    redis = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    windows = defaultdict(lambda: [MicroWindow(w) for w in WINDOWS])
    print("FE started, listening...", flush=True)
    while True:
        try:
            # BRPOP returns (key, payload) or None on timeout
            item = await redis.brpop(LIST_KEY, timeout=5)
            if not item:
                await asyncio.sleep(0.001)
                continue
            _, payload = item
            try:
                j = json.loads(payload)
            except Exception:
                continue
            # expected tick fields: symbol, ts (float seconds), price (float), size (float), side (1 buy / -1 sell)
            sym = j.get("symbol") or j.get("s") or "unknown"
            ts = float(j.get("ts", time.time()))
            price = float(j.get("price") or j.get("p" , 0.0))
            size = float(j.get("size") or j.get("q" , 0.0))
            side = int(j.get("side", 1))
            # push into micro-windows
            ws = windows[sym]
            for w in ws:
                w.push(ts, price, size, side)
            # compute feature vector from snapshots
            feats = {}
            for wdur, w in zip(WINDOWS, ws):
                snap = w.snapshot()
                feats[f"count_{int(wdur*1000)}ms"] = snap.get("count", 0)
                feats[f"vol_{int(wdur*1000)}ms"] = snap.get("volume", 0.0)
                feats[f"imb_{int(wdur*1000)}ms"] = snap.get("buy_volume",0.0)-snap.get("sell_volume",0.0)
                feats[f"pmean_{int(wdur*1000)}ms"] = snap.get("price_mean", 0.0)
            # microprice (example: weighted mid)
            # For safety compute mid from best bid/ask if present; else use last price
            micro = feats.get("pmean_50ms", price)
            # build vector
            feature = {
                "symbol": sym,
                "ts": ts,
                "price": price,
                "microprice": micro,
                **feats
            }
            # push to Redis features list (fast)
            try:
                await redis.rpush(FEATURE_KEY, json.dumps(feature))
            except Exception:
                print("Redis FE push failed", flush=True)
            # also write a simple ILP line to QuestDB (measurement: mexc_features)
            # ILP example: mexc_features,symbol=BTC price=123.4,volume=10 163...
            ilp = f'mexc_features,symbol={sym} price={price},microprice={micro},vol50={feats.get("vol_50ms",0)} {int(ts*1e9)}'
            # async write (fire and forget)
            asyncio.create_task(write_to_questdb(sess, ilp))
        except Exception as e:
            print("FE loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

async def main():
    while True:
        try:
            await fe_loop()
        except Exception as e:
            print("FE crashed", repr(e), flush=True)
            await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(main())
