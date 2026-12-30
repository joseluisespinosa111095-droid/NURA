"""Process-local change hints for the single-instance WhatsApp pilot.

Never queue message content or addresses. Database reads via the existing
authenticated endpoints remain authoritative, including after an instance swap.
"""
import asyncio
from threading import Lock
from uuid import uuid4

_lock = Lock()
_versions: dict[tuple[int, str], str] = {}


def version(scope):
    with _lock:
        return _versions.get(scope, "0" * 32)


def publish(scope):
    with _lock:
        _versions[scope] = uuid4().hex


async def wait(scope, after, request):
    # Bound the wait even when the browser vanishes. No database connection,
    # worker thread or per-browser subscription is reserved while idle.
    for _ in range(50):
        current = version(scope)
        if current != after or await request.is_disconnected():
            return current
        await asyncio.sleep(0.4)
    return version(scope)
