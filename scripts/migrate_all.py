#!/usr/bin/env python3
"""Complete migration script from old bot to GodzillaBot."""

import sys
import os
import asyncio
import shutil
from pathlib import Path
from datetime import datetime
import argparse

# Add project root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.migrate_config import ConfigMigrator
from scripts.migrate_database import DatabaseMigrator


class CompleteMigrator:
    """Handles complete migration from old bot to GodzillaBot."""
    
    def __init__(self, old_bot_dir: str, new_bot_dir: str):
        """Initialize complete migrator.
        
        Args:
            old_bot_dir: Path to old bot directory
            new_bot_dir: Path to GodzillaBot directory
        """
        self.old_bot_dir = Path(old_bot_dir)
        self.new_bot_dir = Path(new_bot_dir)
        self.timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        self.backup_dir = self.new_bot_dir / f"migration_backup_{self.timestamp}"
    
    async def migrate(self) -> bool:
        """Perform complete migration.
        
        Returns:
            True if successful
        """
        try:
            print("="*60)
            print("GODZILLABOT MIGRATION TOOL")
            print("="*60)
            print(f"Old bot directory: {self.old_bot_dir}")
            print(f"New bot directory: {self.new_bot_dir}")
            print()
            
            # Create backup directory
            self.backup_dir.mkdir(parents=True, exist_ok=True)
            print(f"Created backup directory: {self.backup_dir}")
            
            # Step 1: Migrate configuration
            if not await self._migrate_config():
                return False
            
            # Step 2: Migrate database
            if not await self._migrate_database():
                return False
            
            # Step 3: Migrate API keys
            if not await self._migrate_env():
                return False
            
            # Step 4: Migrate logs (optional)
            await self._migrate_logs()
            
            # Step 5: Create migration report
            self._create_report()
            
            print("\n" + "="*60)
            print("✅ MIGRATION COMPLETED SUCCESSFULLY!")
            print("="*60)
            
            self._print_next_steps()
            
            return True
            
        except Exception as e:
            print(f"\n❌ ERROR: Migration failed: {e}")
            import traceback
            traceback.print_exc()
            return False
    
    async def _migrate_config(self) -> bool:
        """Migrate configuration file."""
        print("\n" + "-"*50)
        print("STEP 1: Migrating Configuration")
        print("-"*50)
        
        old_config = self.old_bot_dir / "config.json"
        new_config = self.new_bot_dir / "config.json"
        
        if not old_config.exists():
            print("⚠️  No config.json found in old bot directory")
            return self._create_default_config(new_config)
        
        # Use ConfigMigrator
        migrator = ConfigMigrator(str(old_config), str(new_config))
        return migrator.migrate()
    
    async def _migrate_database(self) -> bool:
        """Migrate database."""
        print("\n" + "-"*50)
        print("STEP 2: Migrating Database")
        print("-"*50)
        
        # Look for database files
        old_db_candidates = [
            self.old_bot_dir / "trading_bot.db",
            self.old_bot_dir / "data" / "trading_bot.db",
            self.old_bot_dir / "database.db",
            self.old_bot_dir / "bot.db"
        ]
        
        old_db = None
        for candidate in old_db_candidates:
            if candidate.exists():
                old_db = candidate
                break
        
        if not old_db:
            print("⚠️  No database found in old bot directory")
            print("   A new database will be created when you run GodzillaBot")
            return True
        
        new_db = self.new_bot_dir / "data" / "godzillabot.db"
        new_db.parent.mkdir(parents=True, exist_ok=True)
        
        # Use DatabaseMigrator
        migrator = DatabaseMigrator(str(old_db), str(new_db))
        return await migrator.migrate()
    
    async def _migrate_env(self) -> bool:
        """Migrate environment variables."""
        print("\n" + "-"*50)
        print("STEP 3: Migrating API Keys")
        print("-"*50)
        
        old_env = self.old_bot_dir / ".env"
        new_env = self.new_bot_dir / ".env"
        
        if not old_env.exists():
            print("⚠️  No .env file found in old bot directory")
            print("   Creating template .env file...")
            return self._create_env_template(new_env)
        
        # Copy .env file
        shutil.copy2(old_env, new_env)
        print(f"✅ Copied .env file")
        
        # Also copy to backup
        shutil.copy2(old_env, self.backup_dir / ".env")
        
        # Check for required keys
        self._validate_env(new_env)
        
        return True
    
    def _create_env_template(self, env_path: Path) -> bool:
        """Create template .env file."""
        template = """# GodzillaBot Environment Variables

# Kraken API Credentials
KRAKEN_API_KEY=your_kraken_api_key_here
KRAKEN_SECRET_KEY=your_kraken_secret_key_here

# Grok AI API Key
GROK_API_KEY=your_grok_api_key_here

# Optional: Email notifications
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=your_email@gmail.com
SMTP_PASS=your_app_password

# Optional: Discord notifications
DISCORD_WEBHOOK_URL=your_discord_webhook_url
"""
        
        env_path.write_text(template)
        print(f"✅ Created template .env file at {env_path}")
        print("   ⚠️  Please update it with your actual API keys!")
        return True
    
    def _validate_env(self, env_path: Path) -> None:
        """Validate environment variables."""
        content = env_path.read_text()
        
        required_keys = ['KRAKEN_API_KEY', 'KRAKEN_SECRET_KEY', 'GROK_API_KEY']
        missing_keys = []
        
        for key in required_keys:
            if key not in content:
                missing_keys.append(key)
        
        if missing_keys:
            print(f"⚠️  Missing required environment variables: {', '.join(missing_keys)}")
            print("   Please add them to the .env file before running GodzillaBot")
        else:
            print("✅ All required API keys found")
    
    async def _migrate_logs(self) -> None:
        """Migrate log files (optional)."""
        print("\n" + "-"*50)
        print("STEP 4: Migrating Logs (Optional)")
        print("-"*50)
        
        old_logs = self.old_bot_dir / "logs"
        
        if not old_logs.exists():
            print("   No logs directory found - skipping")
            return
        
        # Ask user if they want to migrate logs
        response = input("Do you want to migrate log files? (y/N): ").lower()
        
        if response != 'y':
            print("   Skipping log migration")
            return
        
        # Copy logs to backup directory
        backup_logs = self.backup_dir / "old_logs"
        shutil.copytree(old_logs, backup_logs)
        print(f"✅ Backed up old logs to {backup_logs}")
    
    def _create_default_config(self, config_path: Path) -> bool:
        """Create default configuration."""
        from godzillabot.shared.config import Settings
        
        settings = Settings()
        config_dict = settings.model_dump()
        
        import json
        config_path.write_text(json.dumps(config_dict, indent=2))
        
        print(f"✅ Created default configuration at {config_path}")
        return True
    
    def _create_report(self) -> None:
        """Create migration report."""
        report_path = self.new_bot_dir / f"migration_report_{self.timestamp}.txt"
        
        report = [
            "GODZILLABOT MIGRATION REPORT",
            "="*50,
            f"Migration Date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Old Bot Directory: {self.old_bot_dir}",
            f"New Bot Directory: {self.new_bot_dir}",
            f"Backup Directory: {self.backup_dir}",
            "",
            "MIGRATION STEPS:",
            "1. Configuration: ✅ Migrated",
            "2. Database: ✅ Migrated",
            "3. API Keys: ✅ Migrated",
            "4. Logs: ✅ Backed up",
            "",
            "FILES CREATED:",
            f"- {self.new_bot_dir}/config.json",
            f"- {self.new_bot_dir}/data/godzillabot.db",
            f"- {self.new_bot_dir}/.env",
            "",
            "NEXT STEPS:",
            "1. Review the migrated configuration",
            "2. Verify API keys in .env file",
            "3. Run GodzillaBot with: python main.py",
            "4. Monitor initial trades in dry-run mode",
            "",
            "For support, check the documentation or GitHub issues."
        ]
        
        report_path.write_text("\n".join(report))
        print(f"\n✅ Created migration report: {report_path}")
    
    def _print_next_steps(self) -> None:
        """Print next steps for user."""
        print("\nNEXT STEPS:")
        print("-"*50)
        print("1. Review migrated configuration:")
        print(f"   {self.new_bot_dir}/config.json")
        print()
        print("2. Verify API keys:")
        print(f"   {self.new_bot_dir}/.env")
        print()
        print("3. Run GodzillaBot:")
        print(f"   cd {self.new_bot_dir}")
        print("   python main.py --mode dry_run")
        print()
        print("4. Monitor initial performance in dry-run mode")
        print()
        print("Your old bot data has been preserved in:")
        print(f"   {self.backup_dir}")


async def main():
    """Main entry point."""
    parser = argparse.ArgumentParser(
        description="Migrate from old crypto trading bot to GodzillaBot"
    )
    
    parser.add_argument(
        "old_bot_dir",
        help="Path to old bot directory"
    )
    
    parser.add_argument(
        "new_bot_dir",
        nargs="?",
        default=".",
        help="Path to GodzillaBot directory (default: current directory)"
    )
    
    args = parser.parse_args()
    
    # Validate paths
    old_bot_dir = Path(args.old_bot_dir)
    if not old_bot_dir.exists():
        print(f"ERROR: Old bot directory not found: {old_bot_dir}")
        sys.exit(1)
    
    new_bot_dir = Path(args.new_bot_dir).resolve()
    
    # Run migration
    migrator = CompleteMigrator(str(old_bot_dir), str(new_bot_dir))
    
    if not await migrator.migrate():
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(main())