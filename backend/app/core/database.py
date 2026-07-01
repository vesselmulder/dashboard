from sqlalchemy import create_engine, event
from sqlalchemy.orm import declarative_base, sessionmaker

from app.core.config import (
    DATABASE_MAX_OVERFLOW,
    DATABASE_POOL_RECYCLE,
    DATABASE_POOL_SIZE,
    DATABASE_POOL_TIMEOUT,
    DATABASE_URL,
)

_is_sqlite = DATABASE_URL.startswith("sqlite")
_engine_kwargs = {
    "connect_args": {"check_same_thread": False},
} if _is_sqlite else {
    "pool_pre_ping": True,
    "pool_size": DATABASE_POOL_SIZE,
    "max_overflow": DATABASE_MAX_OVERFLOW,
    "pool_timeout": DATABASE_POOL_TIMEOUT,
    "pool_recycle": DATABASE_POOL_RECYCLE,
}

engine = create_engine(
    DATABASE_URL,
    **_engine_kwargs,
)

if _is_sqlite:
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

SessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
