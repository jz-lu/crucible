"""Fixed database failure diagnostics, including errors before route dispatch."""
import logging
import secrets

from sqlalchemy.exc import (DisconnectionError, IntegrityError, OperationalError,
                            SQLAlchemyError, TimeoutError)
from starlette.responses import JSONResponse

logger = logging.getLogger('crucible.database')


class DatabaseErrorBoundary:
    def __init__(self, app, production=False):
        self.app, self.production = app, production

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        started = False

        async def tracked_send(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        except SQLAlchemyError as error:
            identifier = secrets.token_hex(12)
            unavailable = isinstance(error, (OperationalError, DisconnectionError, TimeoutError))
            category = 'unavailable' if unavailable else 'constraint' if isinstance(error, IntegrityError) else 'database'
            # Never stringify the exception: driver DETAIL can contain private
            # values even with SQLAlchemy hide_parameters enabled. Use a route
            # template only after resolution; no raw URL, headers, IDs or query.
            route = getattr(scope.get('route'), 'path', None) or 'admission'
            logger.error('database_failure reference=%s category=%s route=%s',
                         identifier, category, route)
            if started:
                # Do not append an error to an already-started stream or claim
                # it completed. ASGI terminates it with a sanitized exception.
                raise RuntimeError('Database response interrupted; reference=' + identifier) from None
            headers = {'Cache-Control':'no-store', 'X-Content-Type-Options':'nosniff',
                       'Referrer-Policy':'no-referrer', 'X-Frame-Options':'DENY'}
            if unavailable:
                headers['Retry-After'] = '2'
            if self.production:
                headers['Strict-Transport-Security'] = 'max-age=31536000'
            await JSONResponse({'detail':'The request could not be completed. Please try again shortly.',
                                'error_id':identifier}, 503 if unavailable else 500,
                               headers=headers)(scope, receive, send)
