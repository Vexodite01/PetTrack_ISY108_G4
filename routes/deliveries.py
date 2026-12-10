"""Deliveries: receiving and inspecting approved purchase orders (plus provisional direct stock in)."""
from flask import Blueprint, g

import db
from services import procurement
from services.common import today_manila

from .helpers import body_json, client_ip, json_ok, permission_required, render_page

bp = Blueprint("deliveries", __name__)


def page_payload():
    conn = db.get_db()
    today = today_manila()
    awaiting = conn.execute(
        """SELECT po.po_id, po.po_number, po.status, po.order_date, po.expected_delivery_date, s.supplier_id,
                  s.supplier_name, d.delivery_reference
           FROM purchase_orders po JOIN suppliers s ON s.supplier_id = po.supplier_id
           LEFT JOIN deliveries d ON d.po_id = po.po_id
           WHERE po.status IN ('Approved', 'Awaiting Delivery')
           ORDER BY po.expected_delivery_date, po.po_id"""
    ).fetchall()
    items = conn.execute(
        """SELECT i.po_id, i.po_item_id, i.product_id, p.sku, p.product_name, i.quantity_ordered AS ordered_qty,
                  p.quantity_in_stock
           FROM purchase_order_items i JOIN products p ON p.product_id = i.product_id
           JOIN purchase_orders po ON po.po_id = i.po_id
           WHERE po.status IN ('Approved', 'Awaiting Delivery') ORDER BY i.po_item_id"""
    ).fetchall()
    received = conn.execute(
        """SELECT d.delivery_id, d.delivery_reference, d.receipt_number, d.source, d.received_date, d.received_at, d.direct_reason, u.full_name AS received_by_name, u.role AS received_by_role,
                  po.po_number, po.order_date, po.expected_delivery_date, s.supplier_name,
                  COALESCE(SUM(di.accepted_qty), 0)::int AS accepted_qty, COALESCE(SUM(di.damaged_qty), 0)::int AS damaged_qty,
                  COALESCE(SUM(di.missing_qty), 0)::int AS missing_qty,
                  COALESCE(string_agg(p.product_name || ' ×' || di.ordered_qty, ' · ' ORDER BY di.inspection_id), '') AS item_summary
           FROM deliveries d JOIN suppliers s ON s.supplier_id = d.supplier_id
           LEFT JOIN purchase_orders po ON po.po_id = d.po_id
           LEFT JOIN users u ON u.user_id = d.received_by
           LEFT JOIN delivery_inspections di ON di.delivery_id = d.delivery_id
           LEFT JOIN products p ON p.product_id = di.product_id
           WHERE d.status = 'Received'
           GROUP BY d.delivery_id, po.po_number, po.order_date, po.expected_delivery_date, s.supplier_name, u.full_name, u.role
           ORDER BY d.received_date DESC, d.received_at DESC, d.delivery_id DESC"""
    ).fetchall()
    kpis = conn.execute(
        """SELECT (SELECT COUNT(*) FROM purchase_orders WHERE status = 'Awaiting Delivery')::int AS awaiting,
                  (SELECT COUNT(*) FROM purchase_orders WHERE status = 'Approved')::int AS not_sent,
                  (SELECT COUNT(*) FROM deliveries WHERE status = 'Received'
                     AND date_trunc('month', received_date) = date_trunc('month', %(today)s::date))::int AS received_month,
                  (SELECT COUNT(*) FROM defect_logs WHERE source = 'Delivery inspection' AND status = 'Open')::int AS open_discrepancies""",
        {"today": today},
    ).fetchone()
    suppliers = conn.execute(
        "SELECT supplier_id, supplier_name FROM suppliers WHERE is_active ORDER BY supplier_name").fetchall()
    by_po = {}
    for it in items:
        by_po.setdefault(it["po_id"], []).append(it)
    return {
        # Approved orders are listed so staff can see them coming, but only orders the Owner has
        # marked as sent ("Awaiting Delivery") can be received (see services/procurement.RECEIVABLE).
        "awaiting": [dict(po, items=by_po.get(po["po_id"], []), receivable=po["status"] in procurement.RECEIVABLE)
                     for po in awaiting],
        "received": received,
        "kpis": kpis,
        "suppliers": suppliers,
        "today": today.isoformat(),
    }


@bp.route("/inspection")
@permission_required("products.view")
def deliveries_page():
    return render_page("pages/inspection.html", "inspection", page_data=page_payload())


@bp.route("/api/deliveries")
@permission_required("products.view")
def deliveries_data():
    return json_ok(page_payload())


@bp.route("/api/orders/<int:po_id>/receive", methods=["POST"])
@permission_required("deliveries.receive")
def receive(po_id):
    with db.transaction() as conn:
        result = procurement.receive_purchase_order(conn, g.user, po_id, body_json(), client_ip())
    return json_ok(result, 201)


@bp.route("/api/deliveries/direct", methods=["POST"])
@permission_required("stock.direct_in")
def direct_stock_in():
    with db.transaction() as conn:
        result = procurement.direct_stock_in(conn, g.user, body_json(), client_ip())
    return json_ok(result, 201)
