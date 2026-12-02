import os

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, DeclarativeBase

from . import config  # (importing it loads backend/.env)

DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./events.db")
if DATABASE_URL.startswith("sqlite:///./"):
    # Relative to backend/, not to whichever folder the server was started from
    # (otherwise starting it elsewhere silently creates a second, empty database).
    DATABASE_URL = "sqlite:///" + (config.BACKEND_DIR / DATABASE_URL.removeprefix("sqlite:///./")).as_posix()
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}

engine = create_engine(DATABASE_URL, connect_args=connect_args, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after version 2. Existing databases get them without losing data.
_NEW_COLUMNS = {
    "users": {"org_name": "VARCHAR(160) NOT NULL DEFAULT ''", "org_type": "VARCHAR(20) NOT NULL DEFAULT ''",
              "avatar_id": "VARCHAR(32)", "accent": "VARCHAR(20) NOT NULL DEFAULT ''"},
    "events": {"owner_id": "INTEGER", "budget_limit_cents": "BIGINT", "venue_id": "INTEGER",
               "is_free": "BOOLEAN NOT NULL DEFAULT TRUE", "price_cents": "BIGINT",
               "is_exclusive": "BOOLEAN NOT NULL DEFAULT FALSE", "access_code": "VARCHAR(20)"},
    "attendees": {
        "user_id": "INTEGER",
        "status": "VARCHAR(20) NOT NULL DEFAULT 'confirmed'",
        "ticket_code": "VARCHAR(20)",
        "phone": "VARCHAR(40) NOT NULL DEFAULT ''",
        "notes": "TEXT NOT NULL DEFAULT ''",
        "timezone": "VARCHAR(64) NOT NULL DEFAULT ''",
        "checked_in_at": "DATETIME",
    },
}


def init_db() -> None:
    from . import models
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        found = inspect(conn)
        for table, columns in _NEW_COLUMNS.items():
            have = {c["name"] for c in found.get_columns(table)}
            for name, ddl in columns.items():
                if name not in have:
                    conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}"))
        for row in conn.execute(text("SELECT id FROM attendees WHERE ticket_code IS NULL")).all():
            conn.execute(text("UPDATE attendees SET ticket_code = :c WHERE id = :i"),
                         {"c": models.new_ticket_code(), "i": row[0]})
        for sql in ("CREATE UNIQUE INDEX IF NOT EXISTS ux_attendees_ticket ON attendees (ticket_code)",
                    "CREATE INDEX IF NOT EXISTS ix_attendees_user ON attendees (user_id)",
                    "CREATE INDEX IF NOT EXISTS ix_events_owner ON events (owner_id)",
                    "CREATE INDEX IF NOT EXISTS ix_events_venue_id ON events (venue_id)",
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_events_access_code ON events (access_code)"):
            conn.execute(text(sql))
