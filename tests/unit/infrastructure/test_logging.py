"""Unit tests for logging infrastructure."""

import pytest
import logging
from io import StringIO
from godzillabot.infrastructure.logging import (
    ConsoleFormatter,
    StructuredLogger,
    LogContext,
    setup_logging,
)
from godzillabot.shared.constants import Colors


class TestConsoleFormatter:
    """Test console formatter."""
    
    def test_format_info_message(self):
        """Test formatting info messages."""
        formatter = ConsoleFormatter()
        
        # Create a log record
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Starting system",
            args=(),
            exc_info=None
        )
        
        formatted = formatter.format(record)
        
        # Should contain color codes and formatted message
        assert Colors.INFO in formatted
        assert "[Info]" in formatted
        assert "Starting system" in formatted
        assert Colors.RESET in formatted
    
    def test_format_error_message(self):
        """Test formatting error messages."""
        formatter = ConsoleFormatter()
        
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=10,
            msg="Connection failed",
            args=(),
            exc_info=None
        )
        
        formatted = formatter.format(record)
        
        assert Colors.ERROR in formatted
        assert "[Error]" in formatted
        assert "Connection failed" in formatted
    
    def test_format_success_message(self):
        """Test formatting success messages (custom level)."""
        formatter = ConsoleFormatter()
        
        # Add SUCCESS level
        SUCCESS_LEVEL = 25
        logging.addLevelName(SUCCESS_LEVEL, "SUCCESS")
        
        record = logging.LogRecord(
            name="test",
            level=SUCCESS_LEVEL,
            pathname="test.py",
            lineno=10,
            msg="Trade executed successfully",
            args=(),
            exc_info=None
        )
        record.levelname = "SUCCESS"
        
        formatted = formatter.format(record)
        
        assert Colors.SUCCESS in formatted
        assert "[Success]" in formatted
        assert "Trade executed successfully" in formatted
    
    def test_format_with_context(self):
        """Test formatting with additional context."""
        formatter = ConsoleFormatter()
        
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="Processing trade",
            args=(),
            exc_info=None
        )
        
        # Add context to record
        record.trade_id = "12345"
        record.pair = "BTC/USD"
        
        formatted = formatter.format(record)
        
        assert "Processing trade" in formatted
        # Context should not appear in console output (clean style)
        assert "12345" not in formatted
        assert "BTC/USD" not in formatted


class TestStructuredLogger:
    """Test structured logger."""
    
    @pytest.fixture
    def logger(self):
        """Create a structured logger."""
        logger = StructuredLogger("test_logger")
        logger.setLevel(logging.DEBUG)  # Ensure all levels are captured
        return logger
    
    def test_log_with_context(self, logger, caplog):
        """Test logging with structured context."""
        with caplog.at_level(logging.DEBUG):
            with LogContext(trade_id="12345", pair="BTC/USD"):
                logger.info("Processing trade")
        
        # Check that context was logged
        assert len(caplog.records) == 1
        record = caplog.records[0]
        assert hasattr(record, 'trade_id') and record.trade_id == "12345"
        assert hasattr(record, 'pair') and record.pair == "BTC/USD"
        assert record.message == "Processing trade"
    
    def test_nested_context(self, logger, caplog):
        """Test nested logging contexts."""
        with caplog.at_level(logging.DEBUG):
            with LogContext(operation="trading"):
                with LogContext(pair="BTC/USD"):
                    logger.info("Executing trade")
        
        record = caplog.records[0]
        assert hasattr(record, 'operation') and record.operation == "trading"
        assert hasattr(record, 'pair') and record.pair == "BTC/USD"
    
    def test_success_level(self, logger, caplog):
        """Test custom success log level."""
        with caplog.at_level(logging.DEBUG):
            logger.success("Trade completed", amount=0.1, price=50000)
        
        record = caplog.records[0]
        assert record.levelname == "SUCCESS"
        assert hasattr(record, 'amount') and record.amount == 0.1
        assert hasattr(record, 'price') and record.price == 50000
    
    def test_error_with_exception(self, logger, caplog):
        """Test error logging with exception info."""
        try:
            raise ValueError("Test error")
        except ValueError:
            logger.error("Operation failed", exc_info=True)
        
        record = caplog.records[0]
        assert record.levelname == "ERROR"
        assert record.exc_info is not None
        assert "Test error" in record.exc_text
    
    def test_log_with_metrics(self, logger, caplog):
        """Test logging with performance metrics."""
        with caplog.at_level(logging.DEBUG):
            logger.info(
                "Trade executed",
                duration_ms=125.5,
                slippage=0.02,
                profit_usd=50.25
            )
        
        record = caplog.records[0]
        assert hasattr(record, 'duration_ms') and record.duration_ms == 125.5
        assert hasattr(record, 'slippage') and record.slippage == 0.02
        assert hasattr(record, 'profit_usd') and record.profit_usd == 50.25


class TestSetupLogging:
    """Test logging setup."""
    
    def test_setup_console_only(self):
        """Test setting up console-only logging."""
        # Capture console output
        console_stream = StringIO()
        
        logger = setup_logging(
            name="test",
            level="INFO",
            console_enabled=True,
            file_enabled=False,
            console_stream=console_stream
        )
        
        # Log a message
        logger.info("Test message")
        
        # Check console output
        output = console_stream.getvalue()
        assert "[Info]" in output
        assert "Test message" in output
    
    def test_setup_with_file_logging(self, tmp_path):
        """Test setting up with file logging."""
        log_file = tmp_path / "test.log"
        
        logger = setup_logging(
            name="test",
            level="DEBUG",
            console_enabled=True,
            file_enabled=True,
            log_file=str(log_file)
        )
        
        # Log messages
        logger.debug("Debug message")
        logger.info("Info message")
        logger.error("Error message")
        
        # Check file contents
        assert log_file.exists()
        contents = log_file.read_text()
        assert "Debug message" in contents
        assert "Info message" in contents
        assert "Error message" in contents
    
    def test_log_levels(self):
        """Test different log levels."""
        console_stream = StringIO()
        
        logger = setup_logging(
            name="test",
            level="WARNING",
            console_enabled=True,
            file_enabled=False,
            console_stream=console_stream
        )
        
        # Log at different levels
        logger.debug("Debug")  # Should not appear
        logger.info("Info")    # Should not appear
        logger.warning("Warning")  # Should appear
        logger.error("Error")      # Should appear
        
        output = console_stream.getvalue()
        assert "Debug" not in output
        assert "Info" not in output
        assert "Warning" in output
        assert "Error" in output


class TestLogFormatting:
    """Test log message formatting for clean console output."""
    
    def test_portfolio_display_formatting(self):
        """Test formatting for portfolio display."""
        formatter = ConsoleFormatter()
        
        # Test clean separator lines
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg="━" * 50,
            args=(),
            exc_info=None
        )
        
        formatted = formatter.format(record)
        assert "━" * 50 in formatted
    
    def test_multiline_formatting(self):
        """Test formatting multiline messages."""
        formatter = ConsoleFormatter()
        
        msg = """CURRENT PORTFOLIO:
PORTFOLIO VALUE: $32,600.58 ($6,364.18 cash)

HOLDINGS BREAKDOWN:
• BTC: 0.5 ($25,000.00 USD @ $50,000.00)
  └─ Cost Basis: $45,000.00 | Total Invested: $22,500.00
  └─ Current Value: $25,000.00 | P&L: +11.1% ($2,500.00) ✓ PROFITABLE"""
        
        record = logging.LogRecord(
            name="test",
            level=logging.INFO,
            pathname="test.py",
            lineno=10,
            msg=msg,
            args=(),
            exc_info=None
        )
        
        formatted = formatter.format(record)
        
        # Should preserve formatting
        assert "CURRENT PORTFOLIO:" in formatted
        assert "• BTC:" in formatted
        assert "└─" in formatted
        assert "✓ PROFITABLE" in formatted