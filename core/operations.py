"""Low-frequency, private capacity signals. Keep public health independent."""
import os
import threading
import time

from sqlalchemy import text

from core.config import logger
from db_config import SessionLocal

_lock = threading.Lock()
_next_sample = 0.0


def log_server_error(status):
    if 500 <= status < 600:
        logger.error("nura_http_5xx status=%d", status)


def sample_storage():
    global _next_sample
    with _lock:
        now = time.monotonic()
        if now < _next_sample:
            return
        _next_sample = now + 1800
    try:
        # The current Nuradb plan has 1 GB. This measures only this database.
        capacity = int(os.getenv("NURA_STORAGE_BUDGET_BYTES", "1000000000"))
        if capacity <= 0:
            raise ValueError
        with SessionLocal() as session:
            session.execute(text("SET LOCAL statement_timeout = '3s'"))
            used = session.scalar(text("SELECT pg_database_size(current_database())"))
        percent = 100 * used / capacity
        emit = logger.error if percent >= 85 else logger.warning if percent >= 70 else logger.info
        emit("nura_db_size bytes=%d budget_pct=%.1f", used, percent)
    except Exception:
        # Never publish an exception containing connection information.
        logger.warning("nura_db_size unavailable")
