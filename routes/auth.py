"""Sign in, sign out and staff access requests."""
from flask import Blueprint, g, redirect, render_template, request, url_for

import db
from services import auth as auth_service
from services.common import AppError

from .helpers import client_ip, next_url

bp = Blueprint("auth", __name__)


@bp.route("/")
def index():
    return redirect(url_for("dashboard.overview") if g.get("user") else url_for("auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user") and request.method == "GET":
        return redirect(next_url(url_for("dashboard.overview")))
    error, username, status = None, "", 200
    if request.method == "POST":
        # "username" holds a username or an email address; "email" is accepted from older forms/bookmarks.
        username = (request.form.get("username") or request.form.get("email") or "").strip()[:150]
        password = request.form.get("password") or ""
        remember = request.form.get("remember") == "on"
        conn = db.get_db()
        try:
            user = auth_service.authenticate(conn, username, password, client_ip())
            auth_service.start_session(conn, user, remember, client_ip())
            return redirect(next_url(url_for("dashboard.overview")))
        except AppError as exc:
            error, status = exc.message, exc.status
    notice = None
    if request.args.get("expired"):
        notice = "Your session has ended. Please sign in again."
    elif request.args.get("signed_out"):
        notice = "You have signed out."
    elif request.args.get("requested"):
        notice = "Request sent. The shop owner must approve your account before you can sign in."
    # Only a typed username (not an email address) is shown again after a failed attempt; passwords never are.
    return render_template("auth/login.html", error=error, notice=notice,
                           username=username if username and "@" not in username else "",
                           next=next_url("")), status


@bp.route("/logout", methods=["POST"])
def logout():
    auth_service.end_session(db.get_db(), g.get("user"), client_ip())
    return redirect(url_for("auth.login", signed_out=1))


@bp.route("/register", methods=["GET", "POST"])
def register():
    """Public 'Request access' form. New accounts are Staff and stay Pending until the Owner approves."""
    if g.get("user"):
        return redirect(url_for("dashboard.overview"))
    error, fields, form = None, {}, {}
    if request.method == "POST":
        form = {"full_name": request.form.get("full_name", ""), "username": request.form.get("username", ""),
                "email": request.form.get("email", "")}
        try:
            with db.transaction() as conn:
                auth_service.request_account(conn, form["full_name"], form["email"], request.form.get("password"),
                                             request.form.get("confirm_password"), client_ip(),
                                             username=form["username"])
            return redirect(url_for("auth.login", requested=1))
        except AppError as exc:
            error, fields = exc.message, exc.fields
    return render_template("auth/register.html", error=error, fields=fields, form=form), (422 if error else 200)
