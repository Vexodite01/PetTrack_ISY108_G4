"""Owner-controlled Staff accounts and self-service password change."""
from flask import Blueprint, Response, flash, g, redirect, render_template, request, url_for

import db
from services import auth as auth_service
from services.common import AppError, NotFound, ValidationError, audit
from services.profile import normalize_photo

from .helpers import body_json, client_ip, json_ok, login_required, permission_required, render_page, require

bp = Blueprint("accounts", __name__)


@bp.route("/accounts")
@permission_required("accounts.manage")
def accounts_page():
    users = auth_service.list_accounts(db.get_db())
    return render_page("pages/accounts.html", "accounts", page_data={"users": users,
                                                                      "me": g.user["user_id"]})


@bp.route("/api/accounts")
@permission_required("accounts.manage")
def list_accounts():
    return json_ok(auth_service.list_accounts(db.get_db()))


@bp.route("/api/accounts", methods=["POST"])
@permission_required("accounts.manage")
def create_account():
    data = body_json()
    with db.transaction() as conn:
        # Staff accounts only: Owner accounts are provisioned locally with scripts/manage.py.
        user, temp = auth_service.create_user(conn, g.user, data.get("full_name"), data.get("email"),
                                              role="Staff", ip=client_ip(), username=data.get("username"))
    return json_ok({"user": user, "temporary_password": temp}, 201)


@bp.route("/api/accounts/suggest-username")
@permission_required("accounts.manage")
def suggest_username():
    """Suggested username for the Add staff form (the Owner can change it before saving)."""
    name = (request.args.get("full_name") or "").strip()[:100]
    return json_ok({"username": auth_service.suggest_username(db.get_db(), name) if name else ""})


@bp.route("/api/accounts/<int:user_id>/username", methods=["POST"])
@permission_required("accounts.manage")
def change_username(user_id):
    data = body_json()
    with db.transaction() as conn:
        auth_service.change_username(conn, g.user, user_id, data.get("username"), client_ip())
    return json_ok(auth_service.list_accounts(db.get_db()))


@bp.route("/api/accounts/<int:user_id>/status", methods=["POST"])
@permission_required("accounts.manage")
def set_status(user_id):
    data = body_json()
    with db.transaction() as conn:
        auth_service.set_account_status(conn, g.user, user_id, data.get("status"), client_ip())
    return json_ok(auth_service.list_accounts(db.get_db()))


@bp.route("/api/accounts/<int:user_id>/reset-password", methods=["POST"])
@permission_required("accounts.manage")
def reset_password(user_id):
    with db.transaction() as conn:
        temp = auth_service.reset_password(conn, g.user, user_id, client_ip())
    return json_ok({"temporary_password": temp})


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    error, fields, done = None, {}, request.args.get("done") == "1"
    if request.method == "POST":
        try:
            with db.transaction() as conn:
                auth_service.change_password(conn, g.user, request.form.get("current_password"),
                                             request.form.get("new_password"), request.form.get("confirm_password"),
                                             client_ip())
            if g.user["must_change_password"]:
                return redirect(url_for("dashboard.overview"))
            return redirect(url_for("accounts.change_password", done=1))
        except AppError as exc:
            error, fields = exc.message, exc.fields
    forced = bool(g.user["must_change_password"])
    if forced:
        # Simple standalone page: no navigation until the temporary password is replaced.
        return render_template("auth/change_password.html", error=error, fields=fields, forced=True), (422 if error else 200)
    return render_page("pages/password.html", "password", error=error, fields=fields, done=done)


@bp.route("/account/profile", methods=["GET", "POST"])
@login_required
def profile():
    error = None
    if request.method == "POST":
        try:
            action = request.form.get("action")
            if action == "upload":
                photo = normalize_photo(request.files.get("photo"))
            elif action == "remove":
                photo = None
            else:
                raise ValidationError("Choose whether to save or remove your picture.")
            with db.transaction() as conn:
                conn.execute("UPDATE users SET profile_photo = %s WHERE user_id = %s", (photo, g.user["user_id"]))
                audit(conn, g.user, "profile.photo", "user", g.user["user_id"], {"action": action}, client_ip())
            flash("Profile picture saved." if photo else "Profile picture removed.")
            return redirect(url_for("accounts.profile"), code=303)
        except ValidationError as exc:
            error = exc.message
    page = render_page("pages/profile.html", "profile", error=error)
    if error:
        page.status_code = 422
    return page


@bp.get("/account/photo/<int:user_id>")
@login_required
def profile_photo(user_id):
    if user_id != g.user["user_id"]:
        require("accounts.manage")
    row = db.query_one("SELECT profile_photo FROM users WHERE user_id = %s", (user_id,))
    if not row or not row["profile_photo"]:
        raise NotFound("Profile picture not found.")
    return Response(row["profile_photo"], mimetype="image/jpeg")
