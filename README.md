# 🦖 GodzillaBot - Next Generation Crypto Trading Bot

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)
[![Type Checked: mypy](https://img.shields.io/badge/type%20checked-mypy-blue)](http://mypy-lang.org/)
[![Test Coverage](https://img.shields.io/badge/coverage-90%25+-green.svg)]()

GodzillaBot is a complete architectural redesign of the crypto trading bot, featuring a clean domain-driven design, event-driven architecture, and comprehensive test coverage.

## 🏗️ Architecture

GodzillaBot follows Domain-Driven Design (DDD) principles with a hexagonal architecture:

```mermaid
graph TD
    %% Presentation Layer
    subgraph PL ["🎨 Presentation Layer"]
        CI["📟 Console Interface<br/>Clean, Minimal, Symmetrical"]
    end
    
    %% Event Communication
    EB["⚡ Event Bus (AsyncIO)<br/>🔄 Pub/Sub Pattern for Decoupling"]
    
    %% Application Layer - Symmetrical 3x2 Grid
    subgraph AL ["🔧 Application Layer"]
        direction TB
        subgraph ROW1 [" "]
            UC["📋 Use Cases"] 
            CQ["📝 Commands/Queries"]
            EH["🎯 Event Handlers"]
        end
        subgraph ROW2 [" "]
            OR["🎼 Orchestrators"]
            DE["🧠 Decision Engine"]
        end
    end
    
    %% Core Domain Layer - Symmetrical Layout
    subgraph CDL ["💎 Core Domain"]
        direction TB
        subgraph DROW1 [" "]
            EN["📦 Entities"]
            VO["💰 Value Objects"]
            AG["🏗️ Aggregates"]
        end
        subgraph DROW2 [" "]
            DE_EVENTS["📡 Domain Events"]
            REPO_INT["🔌 Repository Interfaces"]
        end
    end
    
    %% Infrastructure Layer - Symmetrical Layout
    subgraph IL ["🛠️ Infrastructure Layer"]
        direction TB
        subgraph IROW1 [" "]
            EA["🏦 Exchange Adapters"]
            AI["🤖 AI Service Adapters"]
        end
        subgraph IROW2 [" "]
            DB["💾 Database Repositories"]
            LOG["📊 Logging Services"]
            CONFIG["⚙️ Configuration Loader"]
        end
    end
    
    %% Vertical Flow Connections
    CI --> EB
    EB --> AL
    AL --> CDL
    CDL --> IL
    
    %% Internal Connections (simplified)
    UC -.-> OR
    CQ -.-> EH
    OR -.-> DE
    
    EN -.-> VO
    EN -.-> DE_EVENTS
    AG -.-> EN
    
    %% Styling
    classDef presentationStyle fill:#e1f5fe,stroke:#01579b,stroke-width:2px
    classDef eventStyle fill:#f3e5f5,stroke:#4a148c,stroke-width:2px
    classDef applicationStyle fill:#e8f5e8,stroke:#1b5e20,stroke-width:2px
    classDef domainStyle fill:#fff3e0,stroke:#e65100,stroke-width:2px
    classDef infrastructureStyle fill:#fce4ec,stroke:#880e4f,stroke-width:2px
    classDef hiddenStyle fill:transparent,stroke:transparent
    
    class PL,CI presentationStyle
    class EB eventStyle
    class AL,UC,CQ,EH,OR,DE applicationStyle
    class CDL,EN,VO,DE_EVENTS,AG,REPO_INT domainStyle
    class IL,EA,AI,DB,LOG,CONFIG infrastructureStyle
    class ROW1,ROW2,DROW1,DROW2,IROW1,IROW2 hiddenStyle
```

## ✨ Key Features

- **Clean Architecture**: Separation of concerns with clear boundaries
- **Event-Driven**: Loose coupling through event-based communication
- **Test-Driven**: >90% test coverage with TDD approach
- **Type Safe**: Full type hints with mypy validation
- **Performance**: Optimized for low-latency trading
- **Modular**: Easy to extend and maintain

## 🚀 Quick Start

### Prerequisites

- Python 3.11 or higher
- TA-Lib library
- Kraken API account
- xAI API account for Grok4

### Installation

```bash
# Clone the repository
git clone <repository-url>
cd GodzillaBot

# Create virtual environment
python -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Install development dependencies
pip install -r requirements-dev.txt

# Install pre-commit hooks
pre-commit install
```

### Configuration

Create a `.env` file in the project root:

```env
# Exchange Configuration
KRAKEN_API_KEY=your_kraken_api_key
KRAKEN_SECRET_KEY=your_kraken_secret_key

# AI Configuration
XAI_API_KEY=your_xai_api_key
GROK_MODEL=grok-4-0709

# Application Settings
LOG_LEVEL=INFO
TRADING_MODE=dry_run
```

### Running the Bot

```bash
# Run the console application
python -m godzillabot

# Run with specific config
python -m godzillabot --config config.json

# Run in different modes
python -m godzillabot --mode backtest
python -m godzillabot --mode dry_run
python -m godzillabot --mode live
```

## 🧪 Testing

### Running Tests

```bash
# Run all tests
pytest

# Run unit tests only
pytest tests/unit

# Run with coverage
pytest --cov=godzillabot --cov-report=html

# Run specific test categories
pytest -m "not integration"  # Skip integration tests
pytest -m performance        # Run performance tests only
```

### Test Categories

- **Unit Tests**: Fast, isolated tests for individual components
- **Integration Tests**: Test component interactions and external services
- **End-to-End Tests**: Full system tests with real scenarios
- **Performance Tests**: Benchmark and latency tests
- **Security Tests**: Security validation and penetration tests

## 📁 Project Structure

```
GodzillaBot/
├── core/                    # Domain Layer
│   ├── entities/           # Core business entities
│   ├── value_objects/      # Immutable value objects
│   ├── events/             # Domain events
│   ├── repositories/       # Repository interfaces
│   └── services/           # Domain services
├── application/            # Application Layer
│   ├── commands/          # Command handlers
│   ├── queries/           # Query handlers
│   ├── use_cases/         # Business use cases
│   ├── orchestrators/     # Process orchestrators
│   └── services/          # Application services
├── infrastructure/        # Infrastructure Layer
│   ├── adapters/         # External service adapters
│   ├── persistence/      # Data persistence
│   ├── messaging/        # Event bus implementation
│   └── logging/          # Logging infrastructure
├── presentation/         # Presentation Layer
│   ├── console/         # Console interface
│   └── api/             # REST API (future)
├── shared/              # Shared Kernel
│   ├── config/         # Configuration management
│   ├── constants/      # Application constants
│   ├── exceptions/     # Custom exceptions
│   └── utils/          # Utility functions
└── tests/              # Test Suite
    ├── unit/           # Unit tests
    ├── integration/    # Integration tests
    ├── e2e/           # End-to-end tests
    └── fixtures/       # Test fixtures
```

## 🔧 Development

### Code Style

The project uses:
- **Black** for code formatting
- **Ruff** for linting
- **mypy** for type checking
- **pre-commit** hooks for quality assurance

### Contributing

1. Create a feature branch
2. Write tests first (TDD)
3. Implement the feature
4. Ensure all tests pass
5. Submit a pull request

### Building Documentation

```bash
cd docs
make html
```

## 📊 Performance

### Benchmarks

- Event processing: >10,000 events/second
- Decision latency: <100ms average
- Market data processing: <50ms
- Trade execution: <1s end-to-end

### Resource Usage

- Memory: <1GB steady state
- CPU: <50% average on 4-core system
- Disk I/O: <100 ops/second
- Network: <1MB/s average

## 🔒 Security

- API keys stored in environment variables
- All sensitive data encrypted at rest
- Comprehensive input validation
- Rate limiting on all external calls
- Audit logging for all trading operations

## 📈 Monitoring

The bot includes comprehensive monitoring:
- Real-time performance metrics
- Health check endpoints
- Prometheus metrics export
- Structured logging with correlation IDs
- Error tracking and alerting

## 🆘 Troubleshooting

### Common Issues

1. **TA-Lib Installation**
   ```bash
   # On Ubuntu/Debian
   sudo apt-get install ta-lib
   
   # On macOS
   brew install ta-lib
   ```

2. **Import Errors**
   ```bash
   # Ensure you're in the virtual environment
   which python  # Should show venv path
   ```

3. **API Connection Issues**
   - Check API keys in .env file
   - Verify network connectivity
   - Check rate limits

## 📝 License

This project is licensed under the MIT License - see the LICENSE file for details.

## ⚠️ Disclaimer

**IMPORTANT**: Cryptocurrency trading involves substantial risk of loss and is not suitable for all investors. This bot is provided as-is without any guarantees. Always test thoroughly with small amounts before using in production.

## 🙏 Acknowledgments

- Built on the foundation of the original crypto trading bot
- Inspired by clean architecture principles
- Thanks to the DDD and event-driven architecture communities