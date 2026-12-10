"""Dashboard (Overview) and shared notifications."""
from flask import Blueprint, g, redirect, request, url_for

import db
from services import insights

from .helpers import json_ok, login_required, permission_required, render_page

bp = Blueprint("dashboard", __name__)


@bp.route("/overview")
@permission_required("dashboard.view")
def overview():
    # Old dashboard deep links (?po= / ?issue= / ?receive=) now open the owning module.
    if request.args.get("po"):
        return redirect(url_for("orders.orders_page", po=request.args["po"]))
    if request.args.get("receive"):
        return redirect(url_for("deliveries.deliveries_page", po=request.args["receive"]))
    if request.args.get("issue"):
        return redirect(url_for("defects.defects_page", issue=request.args["issue"]))
    data = insights.dashboard(db.get_db(), g.user)
    return render_page("pages/overview.html", "overview", page_data=data)


@bp.route("/api/dashboard")
@permission_required("dashboard.view")
def dashboard_data():
    return json_ok(insights.dashboard(db.get_db(), g.user))


@bp.route("/api/notifications")
@login_required
def notifications():
    return json_ok(insights.notifications(db.get_db(), g.user))


# Legacy file names from the static prototype keep working as bookmarks.
@bp.route("/<any('overview.html','products.html','orders.html','inspection.html','defects.html','reports.html'):name>")
def legacy_html(name):
    target = {"overview.html": "dashboard.overview", "products.html": "products.products_page",
              "orders.html": "orders.orders_page", "inspection.html": "deliveries.deliveries_page",
              "defects.html": "defects.defects_page", "reports.html": "reports.reports_page"}[name]
    return redirect(url_for(target, **request.args))


@bp.route("/<any('login.html','register.html'):name>")
def legacy_auth(name):
    return redirect(url_for("auth.login" if name == "login.html" else "auth.register"))
