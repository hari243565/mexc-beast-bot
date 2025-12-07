from pydantic import BaseModel, Field
from typing import Optional

class FeatureIn(BaseModel):
    symbol: str
    ts: float
    price: float
    microprice: float
    # optional windows
    count_50ms: Optional[int] = 0
    vol_50ms: Optional[float] = 0.0
    imb_50ms: Optional[float] = 0.0
    pmean_50ms: Optional[float] = 0.0

class AlphaOut(BaseModel):
    symbol: str
    ts: float
    alpha_score: float
    model_version: str = "mae-v0.1"
    regime: Optional[str] = None
