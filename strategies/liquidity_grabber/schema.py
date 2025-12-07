from pydantic import BaseModel
from typing import Optional

class IntentIn(BaseModel):
    symbol: str
    ts: float
    side: int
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
    strategy: str = "liquidity_grabber"
