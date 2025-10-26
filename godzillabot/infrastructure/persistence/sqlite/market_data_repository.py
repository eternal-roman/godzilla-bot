"""SQLite implementation of market data repository."""

from typing import Optional, List
from datetime import datetime

from godzillabot.core.repositories import MarketDataRepository
from godzillabot.core.entities import MarketData
from godzillabot.core.value_objects import TradingPair, Price, Quantity
from .database import Database


class SQLiteMarketDataRepository(MarketDataRepository):
    """SQLite implementation of market data repository."""
    
    def __init__(self, database: Database):
        """Initialize repository.
        
        Args:
            database: Database connection manager
        """
        self._db = database
    
    async def save(self, market_data: MarketData) -> None:
        """Save market data to the repository."""
        query = """
            INSERT INTO market_data (
                pair_base, pair_quote, bid, ask, last, volume,
                timestamp, high_24h, low_24h, vwap_24h
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        parameters = (
            market_data.pair.base,
            market_data.pair.quote,
            float(market_data.bid.value),
            float(market_data.ask.value),
            float(market_data.last.value),
            float(market_data.volume.value),
            market_data.timestamp.isoformat(),
            float(market_data.high_24h.value) if market_data.high_24h else None,
            float(market_data.low_24h.value) if market_data.low_24h else None,
            float(market_data.vwap_24h.value) if market_data.vwap_24h else None
        )
        
        await self._db.execute(query, parameters)
        await self._db.commit()
    
    async def get_latest(self, pair: TradingPair) -> Optional[MarketData]:
        """Get the latest market data for a trading pair."""
        query = """
            SELECT * FROM market_data 
            WHERE pair_base = ? AND pair_quote = ?
            ORDER BY timestamp DESC
            LIMIT 1
        """
        
        row = await self._db.fetchone(query, (pair.base, pair.quote))
        
        if row is None:
            return None
        
        return self._row_to_market_data(row)
    
    async def get_history(
        self,
        pair: TradingPair,
        start: datetime,
        end: datetime,
        limit: Optional[int] = None
    ) -> List[MarketData]:
        """Get historical market data for a trading pair."""
        query = """
            SELECT * FROM market_data 
            WHERE pair_base = ? AND pair_quote = ?
            AND timestamp >= ? AND timestamp <= ?
            ORDER BY timestamp ASC
        """
        
        if limit is not None:
            query += f" LIMIT {limit}"
        
        parameters = (
            pair.base,
            pair.quote,
            start.isoformat(),
            end.isoformat()
        )
        
        rows = await self._db.fetchall(query, parameters)
        return [self._row_to_market_data(row) for row in rows]
    
    async def delete_old_data(self, before: datetime) -> int:
        """Delete market data older than a given timestamp."""
        query = """
            DELETE FROM market_data 
            WHERE timestamp < ?
        """
        
        cursor = await self._db.execute(query, (before.isoformat(),))
        deleted_count = cursor.rowcount
        await self._db.commit()
        
        return deleted_count
    
    def _row_to_market_data(self, row) -> MarketData:
        """Convert a database row to a MarketData object."""
        return MarketData(
            pair=TradingPair(row['pair_base'], row['pair_quote']),
            bid=Price(row['bid']),
            ask=Price(row['ask']),
            last=Price(row['last']),
            volume=Quantity(row['volume']),
            timestamp=datetime.fromisoformat(row['timestamp']),
            high_24h=Price(row['high_24h']) if row['high_24h'] else None,
            low_24h=Price(row['low_24h']) if row['low_24h'] else None,
            vwap_24h=Price(row['vwap_24h']) if row['vwap_24h'] else None
        )
    
    async def get_recent_ohlcv(
        self,
        pair: TradingPair,
        timeframe: str = "1h",
        limit: int = 200
    ) -> List[dict]:
        """Get recent OHLCV candlestick data for technical analysis.
        
        Args:
            pair: The trading pair
            timeframe: Timeframe/interval (e.g., '1m', '5m', '1h', '4h', '1d')
            limit: Maximum number of candles to return
            
        Returns:
            List of OHLCV dictionaries with keys: timestamp, open, high, low, close, volume
            Ordered by timestamp ascending (oldest first)
        """
        query = """
            SELECT timestamp, open, high, low, close, volume
            FROM ohlcv_data
            WHERE pair_base = ? AND pair_quote = ? AND timeframe = ?
            ORDER BY timestamp ASC
            LIMIT ?
        """
        
        rows = await self._db.fetchall(
            query,
            (pair.base, pair.quote, timeframe, limit)
        )
        
        # Convert rows to dictionaries
        ohlcv_list = []
        for row in rows:
            ohlcv_list.append({
                'timestamp': datetime.fromisoformat(row['timestamp']),
                'open': float(row['open']),
                'high': float(row['high']),
                'low': float(row['low']),
                'close': float(row['close']),
                'volume': float(row['volume'])
            })
        
        return ohlcv_list
    
    async def save_ohlcv(
        self,
        pair: TradingPair,
        timeframe: str,
        ohlcv_data: List[dict]
    ) -> None:
        """Save OHLCV candlestick data to the repository.
        
        Args:
            pair: The trading pair
            timeframe: Timeframe/interval (e.g., '1m', '5m', '1h', '4h', '1d')
            ohlcv_data: List of OHLCV dictionaries with keys: timestamp, open, high, low, close, volume
        """
        if not ohlcv_data:
            return
        
        query = """
            INSERT OR REPLACE INTO ohlcv_data (
                pair_base, pair_quote, timeframe, timestamp,
                open, high, low, close, volume
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """
        
        parameters = []
        for candle in ohlcv_data:
            # Handle timestamp conversion
            timestamp = candle['timestamp']
            if isinstance(timestamp, datetime):
                timestamp_str = timestamp.isoformat()
            else:
                timestamp_str = timestamp
            
            parameters.append((
                pair.base,
                pair.quote,
                timeframe,
                timestamp_str,
                float(candle['open']),
                float(candle['high']),
                float(candle['low']),
                float(candle['close']),
                float(candle['volume'])
            ))
        
        await self._db.executemany(query, parameters)
        await self._db.commit()