"""
PetTrack V5.1 - Flask application factory.

Run locally:      python run.py        (then open http://127.0.0.1:5000)
Run in production (see docs/DEPLOYMENT.md):
    waitress-serve --host=0.0.0.0 --port=8000 --call app:create_app      (Windows or Linux)
    gunicorn --bind 0.0.0.0:8000 wsgi:app                                 (Linux hosts)
"""
import hmac
import logging
import secrets
import uuid
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from flask import Flask, g, jsonify, render_template, request, session
from flask.json.provider import DefaultJSONProvider
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

import db
from config import Config
from routes.helpers import is_htmx, unauthenticated_response, wants_json
from routes.search import allowed_shortcuts
from services import auth as auth_service
from services import permissions
from services.common import MANILA, AppError, iso_manila, today_manila

log = logging.getLogger("pettrack")
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class PetTrackJSON(DefaultJSONProvider):
    """Dates as ISO strings (Philippine time), money as exact decimal strings."""

    sort_keys = False      # keep the server's order (e.g. the report list in Export); Flask 3 ignores JSON_SORT_KEYS

    @staticmethod
    def default(o):
        if isinstance(o, datetime):
            return iso_manila(o)
        if isinstance(o, date):
            return o.isoformat()
        if isinstance(o, Decimal):
            return format(o, "f")
        if isinstance(o, uuid.UUID):
            return str(o)
        return DefaultJSONProvider.default(o)


def create_app(config_object=Config):
    app = Flask(__name__)
    app.json_provider_class = PetTrackJSON
    app.json = PetTrackJSON(app)
    app.config.from_object(config_object)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and generate a secret (see README).")
    if app.config.get("IS_PRODUCTION") and not app.config.get("TESTING"):
        _check_production_settings(app.config)
    app.debug = False                                  # debug mode is never switched on by PetTrack
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    hops = app.config.get("TRUST_PROXY_HOPS") or 0
    if hops > 0:
        # Behind the hosting provider's HTTPS proxy: trust exactly `hops` X-Forwarded-* headers so the real
        # client IP (sign-in throttling, audit log) and https scheme (secure cookies) are seen.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops, x_port=hops, x_prefix=0)

    db.init_app(app)
    static_root = Path(app.static_folder)
    app.config["HTMX_AVAILABLE"] = (static_root / "vendor" / "htmx.min.js").exists()
    # Dokdo (login tagline) is optional; without it the tagline uses a cursive fallback and no 404 is requested.
    app.config["TAGLINE_FONT"] = "font-dokdo" if (static_root / "fonts" / "Dokdo-Regular.ttf").exists() else "font-tagline"
    if not app.config["HTMX_AVAILABLE"]:
        log.warning("static/vendor/htmx.min.js is missing - run `python scripts/fetch_vendor.py` once. "
                    "Pages still work with normal (full page) navigation until then.")

    from routes import accounts, auth, dashboard, defects, deliveries, orders, products, reports, search
    for bp in (auth.bp, accounts.bp, dashboard.bp, products.bp, orders.bp, deliveries.bp, defects.bp,
               reports.bp, search.bp):
        app.register_blueprint(bp)

    # ------------------------------------------------------------------ request lifecycle
    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        g.session_expired = False
        if request.endpoint == "static":
            return None
        if session.get("user_id"):
            user, expired = auth_service.load_session_user(db.get_db())
            g.user, g.session_expired = user, expired
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_urlsafe(32)
        if request.method in UNSAFE_METHODS:
            sent = request.headers.get("X-CSRFToken") or request.form.get("csrf_token") or ""
            if not hmac.compare_digest(sent, session.get("csrf_token", "")):
                if g.session_expired or (session.get("user_id") is None and request.path.startswith("/api/")):
                    return unauthenticated_response()
                return _error(400, "This form has expired. Refresh the page and try again.")
        # Accounts flagged for a password change may only use the change-password page.
        if g.user and g.user["must_change_password"] and request.endpoint not in (
                "accounts.change_password", "auth.logout"):
            if wants_json():
                return jsonify(error="Please change your temporary password first.",
                               code="password_change_required"), 403
            from flask import redirect, url_for
            if is_htmx():
                resp = app.response_class("", 200)
                resp.headers["HX-Redirect"] = url_for("accounts.change_password")
                return resp
            return redirect(url_for("accounts.change_password"))
        return None

    @app.after_request
    def security_headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'self'",
        )
        if request.endpoint != "static":
            resp.headers["Cache-Control"] = "no-store"
            resp.headers.add("Vary", "HX-Request")
        if app.config.get("SESSION_COOKIE_SECURE") and request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp

    # ------------------------------------------------------------------ templates
    @app.template_filter("peso")
    def peso_filter(value, digits=2):
        return "₱" + f"{Decimal(str(value or 0)):,.{digits}f}"

    @app.template_filter("num")
    def num_filter(value):
        return f"{int(value or 0):,}"

    @app.template_filter("manila")
    def manila_filter(value, pattern="%b %d, %Y %I:%M %p"):
        return value.astimezone(MANILA).strftime(pattern) if value else "—"

    @app.template_filter("manila_date")
    def manila_date_filter(value):
        return value.strftime("%b %d, %Y")

    @app.context_processor
    def template_globals():
        user = g.get("user")
        hour = datetime.now(auth_service_tz()).hour
        return {
            "current_user": user,
            "csrf_token": session.get("csrf_token", ""),
            "can": lambda perm: permissions.can(user, perm),
            "user_permissions": permissions.permissions_for(user) if user else {},
            "greeting_part": "morning" if hour < 12 else "afternoon" if hour < 18 else "evening",
            "today": today_manila(),
            "htmx_available": app.config["HTMX_AVAILABLE"],
            "tagline_font": app.config["TAGLINE_FONT"],
            "shop_name": app.config["SHOP_NAME"],
            "asset_version": app.config.get("ASSET_VERSION", "5.1.2"),
            "shortcuts": allowed_shortcuts(user) if user else {"pages": [], "actions": []},
        }

    # ------------------------------------------------------------------ errors
    def _error(status, message, fields=None):
        if wants_json():
            return jsonify(error=message, fields=fields or {}), status
        layout = "layouts/fragment.html" if (is_htmx() and g.get("user")) else (
            "base.html" if g.get("user") else "layouts/standalone.html")
        return render_template("errors/error.html", layout=layout, status=status, message=message,
                               page="error", page_title="PetTrack"), status

    app.handle_app_error = _error

    @app.errorhandler(AppError)
    def handle_app_error(exc):
        return _error(exc.status, exc.message, exc.fields)

    @app.errorhandler(db.DatabaseUnavailable)
    def handle_db_unavailable(exc):
        log.error("Database unavailable: %s", exc)        # details go to the server log only
        if app.config.get("IS_PRODUCTION"):
            message = "PetTrack cannot reach its database right now. Please try again in a few minutes."
        else:
            message = "PetTrack cannot reach the database. Ask the person who manages PetTrack to check the connection."
        if wants_json():
            return jsonify(error=message), 503
        return render_template("errors/database.html", message=message), 503

    @app.errorhandler(HTTPException)
    def handle_http(exc):
        messages = {400: "The request could not be understood.", 403: "You don’t have permission to view this.",
                    404: "That page or record was not found.", 405: "That action is not allowed here.",
                    413: "The request is too large."}
        return _error(exc.code, messages.get(exc.code, exc.description))

    @app.errorhandler(Exception)
    def handle_unexpected(exc):
        log.exception("Unexpected error on %s %s", request.method, request.path)
        return _error(500, "Something went wrong and nothing was saved. Please try again.")

    return app


def _check_production_settings(cfg):
    """Refuse to start a production server with settings that are only acceptable on the shop computer."""
    problems = []
    if len(cfg.get("SECRET_KEY") or "") < 32:
        problems.append("SECRET_KEY must be a long random value (python -c \"import secrets; print(secrets.token_hex(32))\").")
    if not cfg.get("SESSION_COOKIE_SECURE"):
        problems.append("SESSION_COOKIE_SECURE must be 1 in production (PetTrack must be served over HTTPS).")
    if not cfg.get("DB_PASSWORD"):
        problems.append("DB_PASSWORD is empty.")
    if problems:
        raise RuntimeError("APP_ENV=production but the configuration is not safe:\n  - " + "\n  - ".join(problems))


def auth_service_tz():
    from services.common import MANILA
    return MANILA


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=False)      # development only; use run.py
