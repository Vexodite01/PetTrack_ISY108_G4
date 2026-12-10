"""
Shared route helpers: authentication guards, permission checks, HTMX-aware page
rendering and JSON responses.
"""
from datetime import datetime
from functools import wraps
from urllib.parse import quote

from flask import abort, g, jsonify, make_response, redirect, render_template, request, url_for

from services import permissions
from services.common import MANILA, Forbidden, ValidationError

PAGE_TITLES = {
    "overview": "Overview",
    "products": "Products Records",
    "orders": "Purchase Orders",
    "inspection": "Deliveries",
    "defects": "Defective / Missing",
    "reports": "Reports & Insights",
    "accounts": "Staff accounts",
    "password": "Change password",
    "profile": "My Profile",
}


def client_ip():
    return (request.remote_addr or "unknown")[:45]


def is_htmx():
    return request.headers.get("HX-Request") == "true"


def is_history_restore():
    return request.headers.get("HX-History-Restore-Request") == "true"


def wants_json():
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def login_url():
    nxt = request.full_path.rstrip("?") if request.method == "GET" else request.referrer or "/"
    return url_for("auth.login", next=nxt, expired=1 if g.get("session_expired") else None)


def unauthenticated_response():
    target = login_url()
    if wants_json():
        resp = jsonify(error="Your session has ended. Please sign in again.", login_url=target)
        resp.status_code = 401
        return resp
    if is_htmx():
        # Never swap the login page into the content area: tell HTMX to do a full redirect.
        resp = make_response("", 401)
        resp.headers["HX-Redirect"] = target
        return resp
    return redirect(target)


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not g.get("user"):
            return unauthenticated_response()
        return view(*args, **kwargs)
    return wrapped


def require(permission):
    if not permissions.can(g.get("user"), permission):
        raise Forbidden("You don’t have permission to do this. Ask the shop owner.")


def permission_required(permission):
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            require(permission)
            return view(*args, **kwargs)
        return wrapped
    return decorator


def render_page(template, page, **context):
    """Full HTML document for normal requests, only #page-root content for HTMX navigation."""
    partial = is_htmx() and not is_history_restore()
    context.setdefault("page_title", PAGE_TITLES.get(page, "PetTrack"))
    html = render_template(template, page=page, layout="layouts/fragment.html" if partial else "base.html", **context)
    resp = make_response(html)
    if partial:
        # Tell HTMX which URL to push, so programmatic navigation (search results,
        # dashboard links) also updates browser history.
        resp.headers["HX-Push-Url"] = request.full_path.rstrip("?")
    return resp


def json_ok(payload=None, status=200, **extra):
    body = {"ok": True}
    if payload is not None:
        body["data"] = payload
    body.update(extra)
    resp = jsonify(body)
    resp.status_code = status
    return resp


def body_json():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    return data


def next_url(default="/"):
    candidate = request.values.get("next") or ""
    # Only allow local paths to prevent open redirects.
    if candidate.startswith("/") and not candidate.startswith("//") and "\\" not in candidate:
        return candidate
    return default


def quote_path(value):
    return quote(value, safe="/?=&")


def csv_safe(value):
    """Neutralise spreadsheet formulas in text cells (CSV injection) and blank out NULLs."""
    if value is None:
        return ""
    if isinstance(value, str) and (value[:1] in ("\t", "\r", "\n") or value.lstrip()[:1] in ("=", "+", "-", "@")):
        return "'" + value
    return value


# --------------------------------------------------------------------------- exports (V5.1)

EXPORT_PURPOSE_MAX = 120
EXPORT_HEADERS = {
    "sku": "SKU", "movement_id": "Movement ID", "issue_code": "Incident ID",
    "po_number": "PO Number", "sale_number": "Sale Number", "delivery_reference": "Delivery Reference",
    "moved_at": "Movement Time", "sold_at": "Sale Time",
    "approved_at": "Approval Time", "sent_at": "Dispatch Time", "received_at": "Receipt Time",
    "product_name": "Product", "supplier_name": "Supplier", "display_group": "Category Group",
    "unit_cost": "Purchase Cost", "unit_price": "Selling Price", "cost": "Cost of Goods Sold",
    "loss_value": "Recorded Loss", "issue_other": "Issue Detail", "issue_notes": "Incident Notes",
    "minimum_stock": "Reorder Threshold", "quantity_in_stock": "Available Stock",
    "stock_effect": "Stock Change", "quantity_change": "Stock Change", "logged_by_name": "Logged By",
    "value_at_cost": "Inventory Value at Cost", "value_at_price": "Inventory Value at Selling Price",
    "ordered_qty": "Ordered Units", "accepted_qty": "Accepted Units",
    "damaged_qty": "Damaged Units", "missing_qty": "Missing Units", "direct_reason": "Direct Stock-In Reason",
    "unit_value": "Recorded Unit Value",
}

EXPORT_LABELS = {
    "Delivery inspection": "Delivery Inspection", "Existing inventory": "Existing Inventory",
    "Replacement": "Replacement Received", "Credit": "Supplier Credit", "Returned to stock": "Returned to Stock",
    "Opening balance": "Opening Balance",
}


def export_value(column, value):
    if isinstance(value, datetime):
        return value.astimezone(MANILA).strftime("%Y-%m-%d %H:%M")
    if column in ("source", "resolution_type", "movement_type"):
        return EXPORT_LABELS.get(value, value)
    return value


def export_purpose():
    """Optional 'Export purpose' typed by the user (e.g. Monthly inventory review). Never required."""
    text = " ".join((request.values.get("purpose") or "").split())
    if len(text) > EXPORT_PURPOSE_MAX:
        raise ValidationError(f"Keep the export purpose under {EXPORT_PURPOSE_MAX} characters.",
                              {"purpose": f"Keep this under {EXPORT_PURPOSE_MAX} characters."})
    return text or None


def export_header(columns):
    return [EXPORT_HEADERS.get(c, c.replace("_", " ").title()) for c in columns]
