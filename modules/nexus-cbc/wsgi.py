"""WSGI entry point.  gunicorn -b 0.0.0.0:8000 wsgi:application
Mounted under a prefix of a bigger app (no code changes inside the module):
    from werkzeug.middleware.dispatcher import DispatcherMiddleware
    from wsgi import application as cbc
    host.wsgi_app = DispatcherMiddleware(host.wsgi_app, {"/cbc-records": cbc})
Behind a reverse proxy that keeps the prefix, set NEXUS_CBC_BASE=/cbc-records (or send X-Forwarded-Prefix)."""
from nexus_cbc.web import create_app
application = create_app()
