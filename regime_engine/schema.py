from pydantic import BaseModel
from typing import Optional

class FeatureIn(BaseModel):
    symbol: str
    ts: float
    price: float
    microprice: float
    count_50ms: Optional[int] = 0
    vol_50ms: Optional[float] = 0.0
    imb_50ms: Optional[float] = 0.0

class RegimeOut(BaseModel):
    symbol: str
    ts: float
    regime: str
    reason: Optional[str] = None
    meta: Optional[dict] = {}
