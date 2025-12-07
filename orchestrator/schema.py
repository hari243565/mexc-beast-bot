from pydantic import BaseModel
from typing import Optional

class AlphaIn(BaseModel):
    symbol: str
    ts: float
    alpha_score: float
    model_version: Optional[str] = None
    regime: Optional[str] = None

class RegimeIn(BaseModel):
    symbol: str
    ts: float
    regime: str
    meta: Optional[dict] = {}

class IntentOut(BaseModel):
    symbol: str
    ts: float
    side: int       # 1 buy, -1 sell, 0 no-trade
    size: float
    price_hint: Optional[float] = None
    confidence: float
    reason: Optional[str] = None
