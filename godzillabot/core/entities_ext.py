"""Extensions to core entities."""

from godzillabot.core.value_objects import Percentage
from godzillabot.core.entities import MarketData


def calculate_spread_percentage(market_data: MarketData) -> Percentage:
    """Calculate bid-ask spread as percentage of mid price."""
    spread = market_data.ask.value - market_data.bid.value
    mid_price = (market_data.ask.value + market_data.bid.value) / 2
    return Percentage(spread / mid_price * 100)


# Monkey patch the method onto MarketData
MarketData.calculate_spread_percentage = lambda self: calculate_spread_percentage(self)