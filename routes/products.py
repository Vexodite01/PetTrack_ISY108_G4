"""Products Records: product master data, stock monitoring, stock out and stock adjustments."""
import csv
import io
from datetime import datetime

from flask import Blueprint, Response, g, request

import db
from services import insights, inventory
from services.common import MANILA, NotFound, audit

from .helpers import (body_json, client_ip, csv_safe, export_header, export_purpose, json_ok, permission_required,
                      render_page)

bp = Blueprint("products", __name__)

STATUS_FILTERS = {
    "": None,
    "attention": "p.stock_status <> 'Healthy'",
    "lowcritical": "p.stock_status IN ('Low stock', 'Critical')",
    "Out of stock": "p.stock_status = 'Out of stock'",
    "Critical": "p.stock_status = 'Critical'",
    "Low stock": "p.stock_status = 'Low stock'",
    "Healthy": "p.stock_status = 'Healthy'",
}
PAGE_SIZE = 7
PRODUCT_SORTS = {
    "newest": ("Newest added", "p.created_at DESC, p.product_id DESC"),
    "oldest": ("Oldest added", "p.created_at, p.product_id"),
    "stock_low": ("Lowest stock", "p.quantity_in_stock, p.product_id DESC"),
    "stock_high": ("Highest stock", "p.quantity_in_stock DESC, p.product_id DESC"),
    "name": ("Product name A–Z", "lower(p.product_name), p.product_id"),
}


def _filters(args):
    q = (args.get("q") or "").strip()
    group = (args.get("category") or "").strip()
    status = args.get("status") or ""
    if status not in STATUS_FILTERS:
        status = ""
    where, params = ["p.is_active"], {}
    if q:
        params["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        where.append("(p.product_name ILIKE %(q)s OR p.sku ILIKE %(q)s)")
    if group and group.lower() != "all categories":
        params["group"] = group
        where.append("lower(c.display_group) = lower(%(group)s)")
    if STATUS_FILTERS[status]:
        where.append(STATUS_FILTERS[status])          # fixed SQL from the whitelist above, not user text
    return " AND ".join(where), params, {"q": q, "category": group or "All categories", "status": status}


def query_products(args, paginate=True):
    conn = db.get_db()
    where, params, applied = _filters(args)
    sort = args.get("sort", "newest")
    if sort not in PRODUCT_SORTS:
        sort = "newest"
    applied["sort"] = sort
    order_by = PRODUCT_SORTS[sort][1]
    base = f"""FROM products p JOIN product_categories c ON c.category_name = p.category
               LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id WHERE {where}"""
    total = conn.execute(f"SELECT COUNT(*)::int AS n {base}", params).fetchone()["n"]
    try:
        page = max(1, int(args.get("page") or 1))
    except ValueError:
        page = 1
    pages = max(1, -(-total // PAGE_SIZE))
    page = min(page, pages)
    sql = f"""SELECT p.product_id, p.sku, p.product_name, p.category, c.display_group, p.supplier_id, s.supplier_name,
                     p.unit_cost, p.unit_price, p.quantity_in_stock, p.minimum_stock, p.critical_threshold,
                     p.stock_status {base} ORDER BY {order_by}"""
    if paginate:
        sql += " LIMIT %(limit)s OFFSET %(offset)s"
        params = dict(params, limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    rows = conn.execute(sql, params).fetchall()
    return {"rows": rows, "total": total, "page": page, "pages": pages, "page_size": PAGE_SIZE, "filters": applied}


def page_payload(args):
    conn = db.get_db()
    return {
        "list": query_products(args),
        "summary": insights.stock_summary(conn),
        "categories": conn.execute(
            "SELECT category_name, display_group, sku_prefix FROM product_categories ORDER BY sort_order").fetchall(),
        "groups": [r["display_group"] for r in conn.execute(
            "SELECT display_group FROM product_categories GROUP BY display_group ORDER BY MIN(sort_order)").fetchall()],
        "suppliers": conn.execute(
            "SELECT supplier_id, supplier_name FROM suppliers WHERE is_active ORDER BY supplier_name").fetchall(),
    }


@bp.route("/products")
@permission_required("products.view")
def products_page():
    return render_page("pages/products.html", "products", page_data=page_payload(request.args), product_sorts=PRODUCT_SORTS)


@bp.route("/api/products")
@permission_required("products.view")
def list_products():
    return json_ok({"list": query_products(request.args), "summary": insights.stock_summary(db.get_db())})


@bp.route("/api/products/options")
@permission_required("products.view")
def product_options():
    """Compact list of active products for pickers (stock out, purchase orders, defects, direct stock in)."""
    rows = db.get_db().execute(
        """SELECT p.product_id, p.sku, p.product_name, p.unit_cost, p.unit_price, p.quantity_in_stock,
                  p.supplier_id, p.category
           FROM products p WHERE p.is_active ORDER BY p.product_name"""
    ).fetchall()
    return json_ok(rows)


@bp.route("/api/products/next-sku")
@permission_required("products.manage")
def next_sku():
    """Preview of the SKU the server will assign (the real one is generated again, under a lock, when saving)."""
    sku = inventory.next_sku(db.get_db(), request.args.get("category"))
    return json_ok({"sku": sku})


@bp.route("/api/products/<int:product_id>")
@permission_required("products.view")
def product_detail(product_id):
    return json_ok(insights.product_detail(db.get_db(), product_id=product_id))


@bp.route("/api/products/by-sku/<sku>")
@permission_required("products.view")
def product_by_sku(sku):
    detail = insights.product_detail(db.get_db(), sku=sku)
    if not detail["is_active"]:
        raise NotFound(f"No active product found with SKU {sku.upper()}.")
    return json_ok(detail)


@bp.route("/api/products", methods=["POST"])
@permission_required("products.manage")
def create_product():
    with db.transaction() as conn:
        product = inventory.create_product(conn, g.user, body_json(), client_ip())
    return json_ok(product, 201)


@bp.route("/api/products/<int:product_id>", methods=["PATCH"])
@permission_required("products.manage")
def update_product(product_id):
    with db.transaction() as conn:
        inventory.update_product(conn, g.user, product_id, body_json(), client_ip())
    return json_ok(insights.product_detail(db.get_db(), product_id=product_id))


@bp.route("/api/products/<int:product_id>/deactivate", methods=["POST"])
@permission_required("products.manage")
def deactivate_product(product_id):
    with db.transaction() as conn:
        product = inventory.set_product_active(conn, g.user, product_id, False, client_ip())
    return json_ok({"product_id": product_id, "product_name": product["product_name"]})


@bp.route("/api/products/<int:product_id>/adjust", methods=["POST"])
@permission_required("stock.adjust")
def adjust_stock(product_id):
    data = body_json()
    with db.transaction() as conn:
        inventory.adjust_stock(conn, g.user, product_id, data.get("quantity_in_stock"), data.get("reason"), client_ip())
    return json_ok(insights.product_detail(db.get_db(), product_id=product_id))


@bp.route("/api/sales", methods=["POST"])
@permission_required("stock.out")
def record_sale():
    with db.transaction() as conn:
        summary = inventory.record_sale(conn, g.user, body_json(), client_ip())
    return json_ok(summary, 201)


@bp.route("/products/export.csv")
@permission_required("products.view")
def export_products():
    """CSV of the products matching the current search and filters (all pages)."""
    purpose = export_purpose()
    data = query_products(request.args, paginate=False)
    out = io.StringIO()
    out.write("\ufeff")
    writer = csv.writer(out)
    cols = ["sku", "product_name", "category", "display_group", "supplier_name", "unit_cost", "unit_price",
            "quantity_in_stock", "minimum_stock", "critical_threshold", "stock_status"]
    writer.writerow(export_header(cols))
    for row in data["rows"]:
        writer.writerow([csv_safe(row[c]) for c in cols])
    conn = db.get_db()
    audit(conn, g.user, "products.export", "report", "products",
          {"format": "csv", "rows": len(data["rows"]), "filters": data["filters"], "purpose": purpose}, client_ip())
    conn.commit()
    stamp = datetime.now(MANILA).strftime("%Y-%m-%d")
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="pettrack_products_{stamp}.csv"',
                             "X-Row-Count": str(len(data["rows"]))})
