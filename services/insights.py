"""
Read-only queries shared by the Dashboard, notifications, global search and
product details. Every figure is calculated from current PostgreSQL rows.
"""
from datetime import timedelta

from . import permissions
from .common import NotFound, today_manila

SEVERITY_ORDER = "CASE p.stock_status WHEN 'Out of stock' THEN 0 WHEN 'Critical' THEN 1 WHEN 'Low stock' THEN 2 ELSE 3 END"


def stock_summary(conn):
    """Shared inventory figures (Dashboard, Products, Reports use the same definitions).

    total_products  = number of ACTIVE product records ("Active Products"); stock-in does not change it.
    units_in_stock  = total available units across active products; stock-in raises it, stock-out lowers it.
    """
    return conn.execute(
        """SELECT COUNT(*)::int AS total_products,
                  COALESCE(SUM(p.quantity_in_stock), 0)::bigint AS units_in_stock,
                  COUNT(DISTINCT c.display_group)::int AS category_groups,
                  COUNT(*) FILTER (WHERE p.stock_status <> 'Healthy')::int AS needs_attention,
                  COUNT(*) FILTER (WHERE p.stock_status = 'Low stock')::int AS low_stock,
                  COUNT(*) FILTER (WHERE p.stock_status = 'Critical')::int AS critical,
                  COUNT(*) FILTER (WHERE p.stock_status = 'Out of stock')::int AS out_of_stock,
                  COALESCE(SUM(p.quantity_in_stock * p.unit_cost), 0)::numeric(14,2) AS inventory_value
           FROM products p JOIN product_categories c ON c.category_name = p.category
           WHERE p.is_active"""
    ).fetchone()


def dashboard(conn, user):
    today = today_manila()
    summary = stock_summary(conn)
    pending = conn.execute(
        """SELECT COUNT(*)::int AS pending,
                  COUNT(*) FILTER (WHERE expected_delivery_date <= %s)::int AS arriving_week,
                  COUNT(*) FILTER (WHERE status = 'Approved')::int AS not_yet_sent
           FROM purchase_orders WHERE status IN ('Approved', 'Awaiting Delivery')""",
        (today + timedelta(days=7),),
    ).fetchone()
    incidents = conn.execute(
        """SELECT COUNT(*) FILTER (WHERE status = 'Open')::int AS open_incidents,
                  COUNT(*) FILTER (WHERE date_trunc('month', incident_date) = date_trunc('month', %s::date))::int AS this_month
           FROM defect_logs""",
        (today,),
    ).fetchone()
    low_items = conn.execute(
        f"""SELECT p.product_id, p.sku, p.product_name, p.quantity_in_stock, p.minimum_stock, p.stock_status
            FROM products p WHERE p.is_active AND p.stock_status <> 'Healthy'
            ORDER BY {SEVERITY_ORDER}, p.quantity_in_stock, p.product_name LIMIT 6"""
    ).fetchall()
    deliveries = conn.execute(
        """SELECT po.po_id, po.po_number, po.status, po.order_date, po.expected_delivery_date, s.supplier_name,
                  COALESCE((SELECT string_agg(p.product_name || ' ×' || i.quantity_ordered, ', ' ORDER BY i.po_item_id)
                            FROM purchase_order_items i JOIN products p ON p.product_id = i.product_id
                            WHERE i.po_id = po.po_id), '') AS item_summary
           FROM purchase_orders po JOIN suppliers s ON s.supplier_id = po.supplier_id
           WHERE po.status IN ('Approved', 'Awaiting Delivery', 'Received')
           ORDER BY (po.status <> 'Received') DESC, po.order_date DESC, po.po_id DESC
           LIMIT 3"""
    ).fetchall()
    recent_orders = conn.execute(
        """SELECT po.po_id, po.po_number, po.status, s.supplier_name,
                  (SELECT COUNT(*) FROM purchase_order_items i WHERE i.po_id = po.po_id)::int AS item_count
           FROM purchase_orders po JOIN suppliers s ON s.supplier_id = po.supplier_id
           ORDER BY po.order_date DESC, po.po_id DESC LIMIT 5"""
    ).fetchall()
    open_defects = conn.execute(
        """SELECT d.defect_id, d.issue_code, d.issue_type, d.issue_other, d.quantity, p.product_name
           FROM defect_logs d JOIN products p ON p.product_id = d.product_id
           WHERE d.status = 'Open' ORDER BY d.incident_date DESC, d.defect_id DESC LIMIT 5"""
    ).fetchall()
    return {
        "today": today.isoformat(),
        "stats": {**summary, **pending, **incidents},
        "low_stock": low_items,
        "deliveries": deliveries,
        "recent_orders": recent_orders,
        "open_defects": open_defects,
    }


def notifications(conn, user):
    """Active operational alerts (current conditions). These are not 'unread' messages."""
    s = stock_summary(conn)
    receivable = conn.execute(
        "SELECT COUNT(*)::int AS n FROM purchase_orders WHERE status = 'Awaiting Delivery'"
    ).fetchone()["n"]
    open_incidents = conn.execute("SELECT COUNT(*)::int AS n FROM defect_logs WHERE status = 'Open'").fetchone()["n"]
    alerts = []

    def add(key, count, title, sub, href, icon):
        if count:
            alerts.append({"key": key, "count": count, "title": title, "sub": sub, "href": href, "icon": icon})

    plural = lambda n, one, many: one if n == 1 else many  # noqa: E731
    add("stock", s["needs_attention"], f"{s['needs_attention']} low-stock {plural(s['needs_attention'], 'alert', 'alerts')}",
        f"{s['out_of_stock']} out of stock · {s['critical']} critical · {s['low_stock']} low",
        "/products?status=attention", "triangle-alert")
    add("deliveries", receivable, f"{receivable} {plural(receivable, 'delivery', 'deliveries')} pending",
        "Sent orders waiting to be received and inspected", "/inspection", "truck")
    add("incidents", open_incidents, f"{open_incidents} open defect / missing {plural(open_incidents, 'issue', 'issues')}",
        "Waiting for resolution or write-off", "/defects?filter=Open", "package-x")
    if permissions.can(user, "po.approve"):
        awaiting = conn.execute(
            "SELECT COUNT(*)::int AS n FROM purchase_orders WHERE status = 'Pending Approval'").fetchone()["n"]
        add("approvals", awaiting, f"{awaiting} purchase {plural(awaiting, 'order', 'orders')} awaiting approval",
            "Review and approve or reject", "/orders?tab=awaiting", "clipboard-list")
    if permissions.can(user, "po.send"):
        to_send = conn.execute("SELECT COUNT(*)::int AS n FROM purchase_orders WHERE status = 'Approved'").fetchone()["n"]
        add("to_send", to_send, f"{to_send} approved {plural(to_send, 'order', 'orders')} to send",
            "Print or download the PO, send it, then mark it as sent", "/orders?tab=approved", "send")
    if permissions.can(user, "accounts.manage"):
        requests = conn.execute("SELECT COUNT(*)::int AS n FROM users WHERE account_status = 'Pending'").fetchone()["n"]
        add("accounts", requests, f"{requests} staff account {plural(requests, 'request', 'requests')}",
            "Approve or decline in Staff accounts", "/accounts", "circle-user-round")
    return {"alerts": alerts, "has_alerts": bool(alerts)}


def search(conn, user, q, limit=6):
    """Global search across products, purchase orders, deliveries and incidents."""
    q = (q or "").strip()
    if not q:
        return []
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    groups = []
    products = conn.execute(
        """SELECT product_id, sku, product_name, category, quantity_in_stock, stock_status
           FROM products
           WHERE is_active AND (sku ILIKE %(q)s OR product_name ILIKE %(q)s OR category ILIKE %(q)s)
           ORDER BY (upper(sku) = upper(%(raw)s)) DESC, (product_name ILIKE %(prefix)s) DESC, product_name
           LIMIT %(limit)s""",
        {"q": like, "raw": q, "prefix": q.replace("%", "") + "%", "limit": limit},
    ).fetchall()
    groups.append({"name": "Products", "items": [
        {"title": p["product_name"], "sub": f"{p['sku']} · {p['category']} · {p['quantity_in_stock']} in stock",
         "badge": p["stock_status"], "url": f"/products?sku={p['sku']}"} for p in products]})
    orders = conn.execute(
        """SELECT po.po_number, po.status, po.total_amount, s.supplier_name
           FROM purchase_orders po JOIN suppliers s ON s.supplier_id = po.supplier_id
           WHERE po.po_number ILIKE %(q)s OR s.supplier_name ILIKE %(q)s
              OR EXISTS (SELECT 1 FROM purchase_order_items i JOIN products p ON p.product_id = i.product_id
                         WHERE i.po_id = po.po_id AND (p.sku ILIKE %(q)s OR p.product_name ILIKE %(q)s))
           ORDER BY po.order_date DESC, po.po_id DESC LIMIT %(limit)s""",
        {"q": like, "limit": 5},
    ).fetchall()
    groups.append({"name": "Purchase Orders", "items": [
        {"title": o["po_number"], "sub": f"{o['supplier_name']} · ₱{o['total_amount']:,.2f}", "badge": o["status"],
         "url": f"/orders?po={o['po_number']}"} for o in orders]})
    deliveries = conn.execute(
        """SELECT d.delivery_reference, d.receipt_number, d.status, d.source, po.po_number, s.supplier_name
           FROM deliveries d JOIN suppliers s ON s.supplier_id = d.supplier_id
           LEFT JOIN purchase_orders po ON po.po_id = d.po_id
           WHERE d.delivery_reference ILIKE %(q)s OR d.receipt_number ILIKE %(q)s OR s.supplier_name ILIKE %(q)s
           ORDER BY d.created_at DESC LIMIT %(limit)s""",
        {"q": like, "limit": 4},
    ).fetchall()
    groups.append({"name": "Deliveries", "items": [
        {"title": d["receipt_number"] or d["delivery_reference"],
         "sub": " · ".join(x for x in [d["delivery_reference"], d["po_number"] or "Direct stock in", d["supplier_name"]] if x),
         "badge": d["status"],
         "url": (f"/inspection?po={d['po_number']}" if d["po_number"] and d["status"] != "Received"
                 else f"/inspection?tab={'received' if d['status'] == 'Received' else 'awaiting'}&q={d['receipt_number'] or d['delivery_reference']}")}
        for d in deliveries]})
    defects = conn.execute(
        """SELECT d.defect_id, d.issue_code, d.issue_type, d.issue_other, d.quantity, d.status, p.product_name, p.sku
           FROM defect_logs d JOIN products p ON p.product_id = d.product_id
           WHERE d.issue_code ILIKE %(q)s OR p.product_name ILIKE %(q)s OR p.sku ILIKE %(q)s
              OR d.issue_notes ILIKE %(q)s OR d.issue_type ILIKE %(q)s OR d.issue_other ILIKE %(q)s
           ORDER BY d.incident_date DESC, d.defect_id DESC LIMIT %(limit)s""",
        {"q": like, "limit": limit},
    ).fetchall()
    groups.append({"name": "Defects / Incidents", "items": [
        {"title": d["issue_code"],
         "sub": f"{d['product_name']} · {d['sku']} · {d['issue_other'] or d['issue_type']} · Qty {d['quantity']}",
         "badge": d["status"], "url": f"/defects?id={d['defect_id']}"} for d in defects]})
    return [g for g in groups if g["items"]]


def product_detail(conn, product_id=None, sku=None):
    where, param = ("p.product_id = %s", product_id) if product_id is not None else ("p.sku = %s", (sku or "").upper())
    p = conn.execute(
        f"""SELECT p.*, c.display_group, s.supplier_name
            FROM products p JOIN product_categories c ON c.category_name = p.category
            LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id
            WHERE {where}""",
        (param,),
    ).fetchone()
    if p is None:
        raise NotFound("That product was not found.")
    p = dict(p)
    p["inventory_value"] = p["quantity_in_stock"] * p["unit_cost"]
    p["movements"] = conn.execute(
        """SELECT movement_type, quantity_change, balance_after, reference_code, reason, moved_at
           FROM stock_movements WHERE product_id = %s ORDER BY moved_at DESC, movement_id DESC LIMIT 5""",
        (p["product_id"],),
    ).fetchall()
    p["pending_orders"] = conn.execute(
        """SELECT po.po_number, po.status, po.expected_delivery_date, i.quantity_ordered
           FROM purchase_order_items i JOIN purchase_orders po ON po.po_id = i.po_id
           WHERE i.product_id = %s AND po.status IN ('Pending Approval', 'Approved', 'Awaiting Delivery')
           ORDER BY po.expected_delivery_date, po.po_id""",
        (p["product_id"],),
    ).fetchall()
    return p
