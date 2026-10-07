from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from nflbets.config import Settings, get_settings
from nflbets.db.schema import connect, init_db


@contextmanager
def get_connection(settings: Settings | None = None) -> Iterator:
    settings = settings or get_settings()
    init_db(settings.db_path)
    conn = connect(settings.db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
