#!/usr/bin/env python3
# Micro-Alpha Engine (MAE) - async redis consumer -> alpha -> QuestDB ILP
import asyncio, os, json, time, math
from collections import deque
import numpy as np
import aiohttp
import redis.asyncio as aioredis
from feature_schema import FeatureIn, AlphaOut

REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
FEATURE_KEY = os.getenv("FEATURE_KEY", "features:live")
ALPHA_KEY = os.getenv("ALPHA_KEY", "alpha:live")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP", "http://127.0.0.1:9000/ilp")
KALMAN_Q = float(os.getenv("KALMAN_Q", "1e-5"))
KALMAN_R = float(os.getenv("KALMAN_R", "1e-2"))
MODEL_VERSION = "mae-v0.1"
PAUSE_FILE = "/opt/mexc/MAE_PAUSE"

# Minimal Kalman 1D smoother
class Kalman1D:
    def __init__(self, q=KALMAN_Q, r=KALMAN_R):
        self.q = q
        self.r = r
        self.x = None  # state
        self.p = 1.0
    def update(self, measurement):
        if self.x is None:
            self.x = measurement
            self.p = 1.0
            return self.x
        # predict
        p = self.p + self.q
        # gain
        k = p / (p + self.r)
        # update
        self.x = self.x + k * (measurement - self.x)
        self.p = (1 - k) * p
        return self.x

# Simple CUSUM detector
class CusumDetector:
    def __init__(self, thresh=0.01):
        self.thresh = thresh
        self.pos = 0.0
        self.neg = 0.0
    def add(self, val):
        self.pos = max(0.0, self.pos + val)
        self.neg = min(0.0, self.neg + val)
        if self.pos > self.thresh:
            self.pos = 0.0
            return "pos_shock"
        if abs(self.neg) > self.thresh:
            self.neg = 0.0
            return "neg_shock"
        return None

async def write_ilp(session, symbol, alpha, ts):
    # format: measurement,tags fields timestamp_ns
    line = f"mexc_alpha,symbol={symbol} alpha={alpha} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=2) as resp:
            await resp.text()
    except Exception as e:
        print("ILP write failed", e, flush=True)

async def process_loop():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    kalman_map = {}
    cusum_map = {}
    print("MAE started - listening for features...", flush=True)
    while True:
        if os.path.exists(PAUSE_FILE):
            print("MAE paused by file:", PAUSE_FILE, flush=True)
            await asyncio.sleep(1.0)
            continue
        try:
            item = await r.brpop(FEATURE_KEY, timeout=5)
            if not item:
                await asyncio.sleep(0.001)
                continue
            _, payload = item
            try:
                j = json.loads(payload)
            except Exception:
                print("bad json skipping", flush=True)
                continue
            try:
                feat = FeatureIn.model_validate(j)
            except Exception as e:
                # deadletter
                await r.rpush("features:dead", json.dumps({"err": str(e), "payload": j}))
                continue
            sym = feat.symbol
            ts = feat.ts
            price = feat.price
            micro = feat.microprice
            # kalman per-symbol on microprice
            if sym not in kalman_map:
                kalman_map[sym] = Kalman1D()
            k = kalman_map[sym].update(micro)
            # compute micro-delta (smoothed)
            micro_delta = micro - k
            # simple OFI-like normalized score: imb / (vol + eps)
            vol = max(1e-9, float(feat.vol_50ms or 0.0))
            imb = float(feat.imb_50ms or 0.0)
            ofi = imb / vol
            # volatility proxy: use count & price variance approx
            # simplified: alpha linear combination
            alpha_score = 0.6 * ofi + 0.4 * micro_delta
            # CUSUM
            if sym not in cusum_map:
                cusum_map[sym] = CusumDetector(thresh=0.02)
            shock = cusum_map[sym].add(micro_delta)
            regime = "shock" if shock else "normal"
            out = AlphaOut(symbol=sym, ts=ts, alpha_score=float(alpha_score), model_version=MODEL_VERSION, regime=regime)
            # push to redis alpha list
            try:
                await r.rpush(ALPHA_KEY, out.model_dump_json())
            except Exception as e:
                print("redis push alpha failed", e, flush=True)
            # write ILP to QuestDB (fire-and-forget)
            asyncio.create_task(write_ilp(sess, sym, float(alpha_score), ts))
        except Exception as e:
            print("MAE loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

async def main():
    while True:
        try:
            await process_loop()
        except Exception as e:
            print("MAE crashed", repr(e), flush=True)
            await asyncio.sleep(1)

if __name__ == "__main__":
    asyncio.run(main())
