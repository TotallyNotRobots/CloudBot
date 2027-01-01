import io
import logging
from pathlib import Path

import alembic.command
import alembic.config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine, create_engine, inspect

import cloudbot
from cloudbot.bot import AbstractBot, CloudBot, bot_instance
from cloudbot.util.database import get_sync_url


def get_db_version(cfg: alembic.config.Config) -> str:
    sio = io.StringIO()
    original_stdout = cfg.stdout
    cfg.stdout = sio
    alembic.command.current(cfg)
    cfg.stdout = original_stdout
    return sio.getvalue()


def get_schema_version(cfg: alembic.config.Config) -> str:
    sio = io.StringIO()
    original_stdout = cfg.stdout
    cfg.stdout = sio
    alembic.command.heads(cfg)
    cfg.stdout = original_stdout
    return sio.getvalue()


def has_tables(engine: Engine) -> bool:
    """Check if a database has any tables, ignoring the alembic version"""
    with engine.connect() as connection:
        version_table = MigrationContext.configure(connection).version_table
        tables = set(inspect(connection).get_table_names())

    return bool(tables - {version_table})


def needs_schema_upgrade(cfg: alembic.config.Config, engine: Engine) -> bool:
    """Check if a database contains tables which don't match the latest schema

    A database without any tables has nothing to upgrade
    """
    if not has_tables(engine):
        return False

    with engine.connect() as connection:
        context = MigrationContext.configure(connection)
        current = set(context.get_current_heads())

    return current != set(ScriptDirectory.from_config(cfg).get_heads())


def check_db_move(bot: AbstractBot, cfg: alembic.config.Config) -> bool:
    """Ensure it is safe to move data between databases, if that is enabled

    Rows are copied using the latest table definitions, so data from an older
    schema would skip the schema migrations. The target must be empty to avoid
    mixing the moved data with existing rows.
    """
    old_db_url = bot.settings.old_database
    if not (bot.settings.migrate_db and old_db_url):
        return True

    logger = logging.getLogger("cloudbot")
    old_engine = create_engine(get_sync_url(old_db_url))
    try:
        old_outdated = needs_schema_upgrade(cfg, old_engine)
    finally:
        old_engine.dispose()

    if old_outdated:
        logger.fatal(
            'Unable to migrate between databases, the schema of "old_database" is out of date! Set `"migrate_db": false` and `"database"` to the old database, then run `alembic upgrade heads` before trying again. NOTE: ALWAYS take a backup of the database before upgrading!'
        )

    target_has_tables = has_tables(bot.db_engine)
    if target_has_tables:
        logger.fatal(
            'Unable to migrate between databases, the target "database" is not empty! Set `"database"` to an empty database, or set `"migrate_db": false` if the data has already been moved.'
        )

    return not (old_outdated or target_has_tables)


def db_init(bot: AbstractBot | None = None) -> bool:
    if bot is not None:
        return upgrade_db_schema(bot)

    bot = CloudBot(base_dir=Path.cwd())
    try:
        bot.plugin_manager.get_plugin_tables(bot.plugin_dir)
        return upgrade_db_schema(bot)
    finally:
        # This bot is only used for the checks, so don't leave its connections
        # open once the real one starts
        bot.db_engine.dispose()


def upgrade_db_schema(bot: AbstractBot) -> bool:
    logger = logging.getLogger("cloudbot")
    upgrade_enabled = bot.settings.upgrade_schema
    cfg = alembic.config.Config(
        "alembic.ini", "pyproject.toml", attributes={"bot": bot}
    )
    if not check_db_move(bot, cfg):
        return False

    if not upgrade_enabled:
        if get_db_version(cfg) != get_schema_version(cfg):
            logger.fatal(
                'Database schema is out of date and auto-updating is disabled! Use `alembic upgrade heads` or set `"upgrade_schema": true` in the config. NOTE: ALWAYS take a backup of the database before upgrading!'
            )
            return False
    else:
        alembic.command.upgrade(cfg, "heads")

    bot_instance.set(None)
    cloudbot._setup()
    return True
