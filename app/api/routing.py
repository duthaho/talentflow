"""Keep response validation from competing with blocking database work."""

from functools import wraps
from inspect import iscoroutinefunction, signature

from fastapi import APIRouter as FastAPIRouter
from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool


class ResponseRoute(APIRoute):
    def __init__(self, path, endpoint, **kwargs):
        if not iscoroutinefunction(endpoint):
            original = endpoint

            @wraps(original)
            async def call(**values):
                return await run_in_threadpool(original, **values)

            # Resolve postponed annotations in the endpoint's own globals before
            # FastAPI inspects this wrapper's different module namespace.
            call.__signature__ = signature(original, eval_str=True)
            endpoint = call
        # FastAPI validates async endpoints' responses on the event loop. A sync
        # endpoint otherwise queues another worker while its session is still
        # checked out; queued DB checkouts can occupy every available worker.
        super().__init__(path, endpoint, **kwargs)


class APIRouter(FastAPIRouter):
    def __init__(self, *args, route_class=ResponseRoute, **kwargs):
        super().__init__(*args, route_class=route_class, **kwargs)
