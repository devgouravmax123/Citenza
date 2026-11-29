"""Run blocking API handlers off the event loop with an explicit work ceiling."""
from functools import wraps
from threading import BoundedSemaphore

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool


_slots = BoundedSemaphore(2)


def bounded_request(handler):
    @wraps(handler)
    async def call(*args, **kwargs):
        if not _slots.acquire(blocking=False):
            raise HTTPException(503, "Service busy. Please retry shortly.", headers={"Retry-After": "3"})
        try:
            return await run_in_threadpool(handler, *args, **kwargs)
        finally:
            _slots.release()

    return call
