#!/usr/bin/env python3
"""
Regime & Liquidity Engine (RLE)
- consumes features:live (Redis)
- computes EWMA volatility, CUSUM shocks, and lightweight clustering for regimes
- emits regime events to Redis (regime:live) and writes ILP to QuestDB /write
"""
import os, json, time, math, asyncio
from collections import deque, defaultdict
import aiohttp
import numpy as np
import redis.asyncio as aioredis
from sklearn.mixture import GaussianMixture
from schema import FeatureIn, RegimeOut

REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
FEATURE_KEY = os.getenv("FEATURE_KEY", "features:live")
REGIME_KEY = os.getenv("REGIME_KEY", "regime:live")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP", "http://127.0.0.1:9000/write")
PAUSE_FILE = "/opt/mexc/RLE_PAUSE"

# EWMA helper
def ewma(prev, value, alpha):
    if prev is None:
        return value
    return alpha*value + (1-alpha)*prev

# simple CUSUM
class Cusum:
    def __init__(self, thresh=0.02):
        self.pos = 0.0
        self.neg = 0.0
        self.thresh = thresh
    def add(self, x):
        self.pos = max(0.0, self.pos + x)
        self.neg = min(0.0, self.neg + x)
        if self.pos > self.thresh:
            self.pos = 0.0
            return "pos_shock"
        if abs(self.neg) > self.thresh:
            self.neg = 0.0
            return "neg_shock"
        return None

async def write_ilp(session, symbol, regime, ts, meta=None):
    line = f"mexc_regimes,symbol={symbol} regime=\"{regime}\",ts={int(ts)} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as resp:
            await resp.text()
    except Exception as e:
        print("RLE ILP write failed", e, flush=True)

async def main_loop():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    print("RLE started", flush=True)
    # per-symbol rolling arrays for clustering
    window_size = 200  # samples
    storage = defaultdict(lambda: deque(maxlen=window_size))
    ewma_vol = defaultdict(lambda: None)
    cusums = defaultdict(lambda: Cusum(thresh=0.02))
    # clustering models cache
    models = {}
    while True:
        if os.path.exists(PAUSE_FILE):
            print("RLE paused by file", PAUSE_FILE, flush=True)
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
                continue
            try:
                feat = FeatureIn.model_validate(j)
            except Exception as e:
                await r.rpush("features:dead", json.dumps({"err": str(e), "payload": j}))
                continue
            sym = feat.symbol
            ts = feat.ts
            price = feat.price
            # volatility proxy: last price diffs
            if 'last_price' in storage[sym]:
                pass
            # push price diff
            if len(storage[sym])>0:
                last = storage[sym][-1][0]
                diff = price - last
            else:
                diff = 0.0
            storage[sym].append((price, diff, feat.vol_50ms or 0.0, feat.imb_50ms or 0.0))
            # compute EWMA volatility from diffs
            diffs = [d for (_,d,_,_) in storage[sym]]
            var = np.var(diffs) if len(diffs)>1 else 0.0
            ewma_vol[sym] = ewma(ewma_vol[sym], math.sqrt(var), 0.15)
            # CUSUM on diff normalized
            c = cusums[sym].add(diff)
            # Clustering-based regime: we train/update lightweight GMM when buffer fills
            regime_label = "unknown"
            if len(storage[sym]) >= min(50, window_size//4):
                # build feature matrix quickly: [vol, imb, abs(diff), ewma_vol]
                arr = np.array([[row[2], row[3], abs(row[1]), ewma_vol[sym] or 0.0] for row in storage[sym]])
                # scale small numeric guard
                arr = np.nan_to_num(arr, nan=0.0, posinf=0.0, neginf=0.0)
                # train small GMM with 3 components (fast)
                try:
                    gmm = GaussianMixture(n_components=3, covariance_type='diag', random_state=1)
                    gmm.fit(arr)
                    labels = gmm.predict(arr)
                    # get last label as regime estimate
                    last_label = int(labels[-1])
                    # map label -> regime using heuristics: check mean vol of cluster
                    means = [arr[labels==k][:,0].mean() if (labels==k).any() else 0.0 for k in range(3)]
                    # highest mean vol => "volatility"
                    idx = int(np.argmax(means))
                    if last_label == idx:
                        regime_label = "volatility"
                    else:
                        # check sign of imbalance mean
                        imb_means = [arr[labels==k][:,1].mean() if (labels==k).any() else 0.0 for k in range(3)]
                        idx2 = int(np.argmax(np.abs(imb_means)))
                        if last_label == idx2 and abs(imb_means[idx2]) > 0.5:
                            regime_label = "orderflow_dominant"
                        else:
                            regime_label = "neutral"
                except Exception as e:
                    regime_label = "cluster_error"
            # combined reasoning
            if c is not None:
                regime_label = "shock"
            if ewma_vol[sym] is not None and ewma_vol[sym] > 0.0005:
                # volatility elevated threshold (tunable)
                regime_label = "volatility"
            # prepare output
            out = RegimeOut(symbol=sym, ts=ts, regime=regime_label, reason="gmm+ewma+cU", meta={"ewma_vol": float(ewma_vol.get(sym) or 0.0)})
            try:
                await r.rpush(REGIME_KEY, out.model_dump_json())
            except Exception as e:
                print("redis push regime failed", e, flush=True)
            # persist
            asyncio.create_task(write_ilp(sess, sym, regime_label, ts))
        except Exception as e:
            print("RLE main loop error", repr(e), flush=True)
            await asyncio.sleep(0.2)

async def write_ilp(session, symbol, regime, ts):
    line = f"mexc_regimes,symbol={symbol} regime=\"{regime}\" {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as resp:
            await resp.text()
    except Exception as e:
        print("RLE ILP write failed", e, flush=True)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main_loop())
