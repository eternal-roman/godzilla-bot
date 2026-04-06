"""Market data endpoint."""

from fastapi import APIRouter, Request, HTTPException

from dashboard.schemas import MarketDataResponse

router = APIRouter()


@router.get("/market/{pair}", response_model=MarketDataResponse)
async def get_market_data(pair: str, request: Request):
    state = request.app.state.event_bus.state

    # Normalize pair format (URL may use BTC-USD or BTCUSD)
    normalized = pair.replace("-", "/").upper()
    if "/" not in normalized and len(normalized) >= 6:
        normalized = normalized[:3] + "/" + normalized[3:]

    price_data = state.prices.get(normalized)
    if not price_data:
        raise HTTPException(status_code=404, detail=f"No data for {normalized}")

    return MarketDataResponse(
        pair=normalized,
        bid=price_data.get("bid", 0),
        ask=price_data.get("ask", 0),
        last=price_data.get("last", 0),
        spread_pct=price_data.get("spread_pct", 0),
        volume=price_data.get("volume"),
        high_24h=price_data.get("high_24h"),
        low_24h=price_data.get("low_24h"),
    )
