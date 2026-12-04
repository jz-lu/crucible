"""Separate admission for retained source/report bodies, not ordinary browsing."""
from contextlib import ExitStack
import re

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from .generation import GenerationBusy, GenerationLimiter


LARGE_READ = re.compile(
    r'/api/(?:methods/[0-9a-fA-F-]{36}/source(?:/download)?'
    r'|resource-publications/[0-9a-f]{64}/download)')


def is_large_read(scope):
    return (scope['type'] == 'http' and scope['method'] in {'GET', 'HEAD'}
            and LARGE_READ.fullmatch(scope['path']) is not None)


class LargeReadAdmission:
    """Hold non-queueing capacity through serialization and final response send.

    Two reads per process, at most one per authenticated account (or anonymous
    peer in open mode). Shared DB rate buckets also cover workers/replicas.
    The route still makes its normal fresh object-visibility checks. No payload
    cache, authorization cache, temporary archive or additional service is used.
    """
    def __init__(self, throttle):
        self.throttle = throttle
        self.limiter = GenerationLimiter(2, max_per_account=1)

    async def __call__(self, app, scope, receive, send, account_id):
        request = Request(scope)
        peer = request.client.host if request.client else 'unknown'
        identity = 'account:' + account_id if account_id else 'peer:' + peer
        stack = ExitStack()
        try:
            stack.enter_context(self.limiter.slot(identity))
        except GenerationBusy:
            return await JSONResponse({'detail': 'Downloads are busy. Please retry shortly.'}, 503,
                headers={'Retry-After': '2', 'Cache-Control': 'no-store'})(scope, receive, send)
        with stack:
            def rate_limit():
                self.throttle(request, 'large-read', 20, 60, account_id=account_id)
                self.throttle(request, 'large-read-global', 60, 60, account_id='all')
            try:
                await run_in_threadpool(rate_limit)
            except HTTPException as error:
                return await JSONResponse({'detail': error.detail}, error.status_code,
                    headers={**(error.headers or {}), 'Cache-Control': 'no-store'})(scope, receive, send)
            # A slow transfer still owns its slot. Cancellation, disconnect or
            # downstream exceptions release it without starting a second body.
            return await app(scope, receive, send)
