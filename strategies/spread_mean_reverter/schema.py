from pydantic import BaseModel
from typing import Optional

class IntentIn(BaseModel):
    symbol: str
    ts: float
    side: int        # 1 buy, -1 sell, 0 no-trade
    size: float
    price_hint: Optional[float] = None
    confidence: float
    reason: Optional[str] = None

class OrderOut(BaseModel):
    symbol: str
    ts: float
    side: int
    size: float
    limit_price: Optional[float] = None
    type: str = "limit"
    confidence: float
    strategy: str = "spread_mean_reverter"
