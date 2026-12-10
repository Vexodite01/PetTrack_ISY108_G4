"""
WSGI entry point for production servers (V5.1).

    gunicorn --bind 0.0.0.0:$PORT wsgi:app          (Linux hosting)
    waitress-serve --host=0.0.0.0 --port=$PORT wsgi:app

All settings come from environment variables (see .env.example and docs/DEPLOYMENT.md).
"""
from app import create_app

app = create_app()
