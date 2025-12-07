#!/usr/bin/env python3
"""
Strategy Orchestrator
- consumes alpha:live and monitors latest regime:live
- fuses alpha_score + regime adjustments + safety gates
- emits exec intents to Redis exec:intent:live
- persists intents to QuestDB via ILP /write
"""
import os, json, time, asyncio
from math import copysign
from typing import Dict, Optional
import aiohttp
import redis.asyncio as aioredis
from schema import AlphaIn, RegimeIn, IntentOut
import statistics

REDIS_URL = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0")
ALPHA_KEY = os.getenv("ALPHA_KEY", "alpha:live")
REGIME_KEY = os.getenv("REGIME_KEY", "regime:live")
INTENT_KEY = os.getenv("INTENT_KEY", "exec:intent:live")
QDB_ILP_HTTP = os.getenv("QDB_ILP_HTTP", "http://127.0.0.1:9000/write")
PAUSE_FILE = "/opt/mexc/ORCH_PAUSE"

# Safety parameters (tune later)
MIN_CONFIDENCE = float(os.getenv("ORCH_MIN_CONF", "0.15"))
MAX_SIZE = float(os.getenv("ORCH_MAX_SIZE", "0.5"))   # default fractional size (example: 0.5 unit)
VOLATILITY_PENALTY = float(os.getenv("ORCH_VOL_PEN", "0.5"))
SHOCK_PENALTY = float(os.getenv("ORCH_SHOCK_PEN", "0.0"))

# In-memory last regime per symbol
last_regime: Dict[str, RegimeIn] = {}
# simple queue for recent confidence metrics (for adaptive thresholds)
recent_conf = []

async def write_ilp(session, symbol, side, size, conf, ts):
    # store intent with minimal fields
    line = f"mexc_intents,symbol={symbol} side={side},size={size},conf={conf} {int(ts*1e9)}"
    try:
        async with session.post(QDB_ILP_HTTP, data=line, timeout=3) as resp:
            await resp.text()
    except Exception as e:
        print("Intent ILP write failed", e, flush=True)

def fuse_score(alpha_score: float, regime: Optional[str], meta: Optional[dict]) -> float:
    # baseline: clamp alpha_score
    s = max(min(alpha_score, 5.0), -5.0)
    # regime adjustments
    if regime is None:
        return s
    if regime == "shock":
        s = s * 0.0  # block during shocks
    elif regime == "volatility":
        s = s * 0.5
    elif regime == "orderflow_dominant":
        s = s * 1.2
    elif regime == "neutral":
        s = s
    return s

def size_from_confidence(conf: float) -> float:
    # basic mapping: confidence -> size (bounded)
    base = min(max(conf, 0.0), 1.0)
    return round(base * MAX_SIZE, 6)

async def main_loop():
    r = aioredis.from_url(REDIS_URL)
    sess = aiohttp.ClientSession()
    print("Orchestrator started", flush=True)
    while True:
        if os.path.exists(PAUSE_FILE):
            print("Orchestrator paused by", PAUSE_FILE, flush=True)
            await asyncio.sleep(1.0)
            continue
        try:
            item = await r.brpop(ALPHA_KEY, timeout=5)
            if not item:
                await asyncio.sleep(0.001)
                continue
            _, payload = item
            try:
                j = json.loads(payload)
                alpha = AlphaIn.model_validate(j)
            except Exception as e:
                # deadletter
                await r.rpush("alpha:dead", json.dumps({"err": str(e), "payload": payload}))
                continue
            sym = alpha.symbol
            ts = alpha.ts
            # fetch last regime for this symbol (non-blocking)
            reg_json = await r.lindex(REGIME_KEY, -1)  # last element
            regime_obj = None
            if reg_json:
                try:
                    rj = json.loads(reg_json)
                    reg_temp = RegimeIn.model_validate(rj)
                    if reg_temp.symbol == sym:
                        regime_obj = reg_temp
                        last_regime[sym] = reg_temp
                except Exception:
                    regime_obj = last_regime.get(sym)
            else:
                regime_obj = last_regime.get(sym)
            regime_label = regime_obj.regime if regime_obj else None
            # fuse scores
            fused = fuse_score(alpha.alpha_score, regime_label, getattr(regime_obj, "meta", {}))
            # safety gates
            # gate 1: minimum confidence
            conf = abs(fused)
            # dynamic threshold: use recent_conf median (robust) to avoid thresholding into zero
            if recent_conf:
                med = statistics.median(recent_conf[-100:]) if len(recent_conf)>=3 else 0.0
                dynamic_min = max(MIN_CONFIDENCE, med*0.5)
            else:
                dynamic_min = MIN_CONFIDENCE
            # gate 2: shock/regime immediate block
            if regime_label == "shock" or conf < dynamic_min:
                # produce a no-trade intent (side=0)
                intent = IntentOut(symbol=sym, ts=ts, side=0, size=0.0, confidence=conf, reason="gated")
                try:
                    await r.rpush(INTENT_KEY, intent.model_dump_json())
                except Exception:
                    print("redis push intent failed", flush=True)
                # persist minimal ILP
                asyncio.create_task(write_ilp(sess, sym, 0, 0.0, conf, ts))
                recent_conf.append(conf)
                continue
            # decide side from sign of fused
            side = 1 if fused > 0 else -1
            size = size_from_confidence(conf)
            price_hint = None
            # reason summary
            reason = f"fused|regime={regime_label}"
            intent = IntentOut(symbol=sym, ts=ts, side=side, size=size, price_hint=price_hint, confidence=conf, reason=reason)
            # publish intent
            try:
                await r.rpush(INTENT_KEY, intent.model_dump_json())
            except Exception:
                print("redis push intent failed", flush=True)
            # persist to QuestDB
            asyncio.create_task(write_ilp(sess, sym, side, size, conf, ts))
            recent_conf.append(conf)
            # keep recent_conf bounded
            if len(recent_conf) > 10000:
                recent_conf.pop(0)
        except Exception as e:
            print("Orchestrator loop error", repr(e), flush=True)
            await asyncio.sleep(0.1)

if __name__ == "__main__":
    import asyncio
    asyncio.run(main_loop())
