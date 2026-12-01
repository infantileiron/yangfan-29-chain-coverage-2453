import os

# Settings are read at import time, so the test database must be chosen first.
os.environ.setdefault("DATABASE_URL", "sqlite:///" + os.path.join(os.path.dirname(__file__), "test.db"))
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("JWT_SECRET", "test-secret-" + "x" * 32)
os.environ.setdefault("JWT_ISSUER", "yangfan-test")
os.environ.setdefault("ARTIFACTS_DIR", os.path.join(os.path.dirname(__file__), "artifacts"))
os.environ.setdefault("SEED_DEMO", "false")

from sqlalchemy import event  # noqa: E402

from src.config.settings import engine  # noqa: E402

if engine.dialect.name == "sqlite":
    # pysqlite's legacy mode never starts a transaction for DML, which would
    # make rollback tests pass vacuously.  Emit BEGIN explicitly so the tests
    # see the same transactional behaviour as PostgreSQL.
    @event.listens_for(engine, "connect")
    def _disable_implicit_transactions(dbapi_connection, _record):
        dbapi_connection.isolation_level = None

    @event.listens_for(engine, "begin")
    def _emit_begin(connection):
        connection.exec_driver_sql("BEGIN")
