"""Global search (header search box, Cmd/Ctrl+K)."""
from flask import Blueprint, g, request

import db
from services import insights, permissions

from .helpers import json_ok, login_required

bp = Blueprint("search", __name__)

PAGES = [
    {"title": "Overview", "sub": "Dashboard, alerts & recent stock activity", "url": "/overview", "page": "overview",
     "keywords": "overview dashboard home summary alerts", "perm": "dashboard.view"},
    {"title": "Products", "sub": "Inventory, SKUs & stock levels", "url": "/products", "page": "products",
     "keywords": "products inventory stock sku items catalog", "perm": "products.view"},
    {"title": "Orders", "sub": "Purchase orders & suppliers", "url": "/orders", "page": "orders",
     "keywords": "orders purchase po supplier procurement", "perm": "products.view"},
    {"title": "Deliveries", "sub": "Receive & inspect deliveries", "url": "/inspection", "page": "inspection",
     "keywords": "inspection inspect delivery deliveries receive receiving stock in", "perm": "products.view"},
    {"title": "Defective / Missing", "sub": "Damaged & missing item incidents", "url": "/defects", "page": "defects",
     "keywords": "defects defect issues damaged missing resolve iss incident", "perm": "products.view"},
    {"title": "Reports", "sub": "Inventory, sales & purchase reports", "url": "/reports", "page": "reports",
     "keywords": "reports sales profit valuation analytics export", "perm": "reports.view"},
]
ACTIONS = [
    {"title": "+ Stock In", "sub": "Receive & inspect an incoming delivery", "url": "/inspection?action=stockin",
     "keywords": "stock in stockin receive delivery add inventory", "perm": "deliveries.receive"},
    {"title": "+ Create Purchase Order", "sub": "Prepare a new purchase order", "url": "/orders?action=create",
     "keywords": "create purchase order new po add order", "perm": "po.create"},
    {"title": "+ Log Defect", "sub": "Record a damaged or missing item", "url": "/defects?action=log",
     "keywords": "log defect report issue damaged missing new", "perm": "incidents.log"},
    {"title": "Record stock out", "sub": "Record a sale and deduct stock", "url": "/products?action=stockout",
     "keywords": "stock out sale sell record deduct", "perm": "stock.out"},
]


def allowed_shortcuts(user):
    strip = lambda items: [{k: v for k, v in i.items() if k != "perm"} for i in items if permissions.can(user, i["perm"])]  # noqa: E731
    return {"pages": strip(PAGES), "actions": strip(ACTIONS)}


@bp.route("/api/search")
@login_required
def search():
    q = (request.args.get("q") or "").strip()[:80]
    return json_ok({"q": q, "groups": insights.search(db.get_db(), g.user, q) if q else []})
