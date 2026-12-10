"""
Reports & insights. Everything is calculated on demand from PostgreSQL:

* stock in / stock out           -> stock_movements in the selected date range
* inventory valuation            -> current quantity x unit cost (purchase cost)
* sales revenue / cost of goods  -> sales + sale_items (selling price vs. cost snapshot)
* low-stock trend                -> each product's end-of-day balance rebuilt from the
                                    movement ledger, compared with its CURRENT thresholds
                                    (threshold history is not stored; see ASSUMPTIONS.md)
* defect summary                 -> defect_logs by issue type
* purchase orders / deliveries   -> purchase_orders, deliveries, delivery_inspections
"""
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal

from .common import MANILA, ValidationError, today_manila
from .incidents import ISSUE_TYPES

RANGES = ("today", "week", "month", "all")
STOCK_IN_TYPES = ("Delivery received", "Direct stock in", "Replacement received", "Returned to stock")
STOCK_IN_SQL = "(" + ", ".join(f"'{t}'" for t in STOCK_IN_TYPES) + ")"   # constant list, not user input


def range_bounds(conn, key, date_from=None, date_to=None):
    today = today_manila()
    if key == "today":
        return today, today
    if key == "month":
        return today.replace(day=1), today
    if key == "all":
        row = conn.execute(
            """SELECT LEAST(
                   (SELECT MIN((moved_at AT TIME ZONE 'Asia/Manila')::date) FROM stock_movements),
                   (SELECT MIN((sold_at AT TIME ZONE 'Asia/Manila')::date) FROM sales WHERE status = 'Confirmed'),
                   (SELECT MIN(order_date) FROM purchase_orders),
                   (SELECT MIN(received_date) FROM deliveries WHERE status = 'Received'),
                   (SELECT MIN(incident_date) FROM defect_logs)
               ) AS first""").fetchone()
        return min(row["first"] or today, today), today
    if key == "custom":
        try:
            start, end = date.fromisoformat(date_from or ""), date.fromisoformat(date_to or "")
        except ValueError as exc:
            raise ValidationError("Enter a valid start and end date.") from exc
        if start > end or end > today:
            raise ValidationError("Choose a start date on or before the end date, through today.")
        return start, end
    return today - timedelta(days=6), today          # "week" = last 7 days including today


def parse_range(value):
    return value if value in (*RANGES, "custom") else "week"


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" if q else None


PRODUCT_FILTER = "(%(q)s::text IS NULL OR p.product_name ILIKE %(q)s OR p.sku ILIKE %(q)s OR p.category ILIKE %(q)s)"
MOVEMENT_FILTER = f"""({PRODUCT_FILTER} OR m.reference_code ILIKE %(q)s OR u.full_name ILIKE %(q)s)"""


def movement_rows(conn, start, end, q=None, limit=None):
    sql = f"""
        SELECT m.movement_id, m.moved_at, p.product_id, p.sku, p.product_name, p.category, m.movement_type,
               m.quantity_change, m.balance_after, m.reference_code, m.reason, u.full_name AS performed_by,
               CASE WHEN m.movement_type = 'Sale recorded' THEN si.unit_price
                    WHEN m.movement_type IN ('Inventory defect', 'Replacement received', 'Returned to stock') THEN df.unit_cost
                    WHEN m.movement_type = 'Delivery received' THEN pi.unit_cost END AS unit_value
        FROM stock_movements m
        JOIN products p ON p.product_id = m.product_id
        JOIN users u ON u.user_id = m.created_by
        LEFT JOIN sale_items si ON si.sale_id = m.sale_id AND si.product_id = m.product_id
        LEFT JOIN defect_logs df ON df.defect_id = m.defect_id
        LEFT JOIN deliveries dl ON dl.delivery_id = m.delivery_id
        LEFT JOIN purchase_order_items pi ON pi.po_id = dl.po_id AND pi.product_id = m.product_id
        WHERE (m.moved_at AT TIME ZONE 'Asia/Manila')::date BETWEEN %(start)s AND %(end)s
          AND {MOVEMENT_FILTER}
        ORDER BY m.moved_at DESC, m.movement_id DESC"""
    if limit:
        sql += " LIMIT %(limit)s"
    return conn.execute(sql, {"start": start, "end": end, "q": _like(q), "limit": limit}).fetchall()


def report_data(conn, range_key="week", q=None, date_from=None, date_to=None, *, include_trend=True):
    range_key = parse_range(range_key)
    start, end = range_bounds(conn, range_key, date_from, date_to)
    snapshot_at = datetime.now(MANILA)
    like = _like(q)
    params = {"start": start, "end": end, "q": like}
    product_filter = PRODUCT_FILTER

    totals = _totals(conn, params)

    valuation = conn.execute(
        f"""SELECT c.display_group AS name, COALESCE(SUM(p.quantity_in_stock * p.unit_cost), 0)::numeric(14,2) AS value,
                   COALESCE(SUM(p.quantity_in_stock * p.unit_price), 0)::numeric(14,2) AS retail_value
            FROM products p JOIN product_categories c ON c.category_name = p.category
            WHERE p.is_active AND {product_filter}
            GROUP BY c.display_group ORDER BY value DESC, name""",
        params,
    ).fetchall()

    sales = conn.execute(
        f"""SELECT COALESCE(SUM(si.line_total), 0)::numeric(14,2) AS revenue,
                   COALESCE(SUM(si.quantity * si.unit_cost), 0)::numeric(14,2) AS cost_of_goods,
                   COUNT(DISTINCT s.sale_id)::int AS sale_count
            FROM sales s JOIN sale_items si ON si.sale_id = s.sale_id JOIN products p ON p.product_id = si.product_id
            WHERE s.status = 'Confirmed' AND (s.sold_at AT TIME ZONE 'Asia/Manila')::date BETWEEN %(start)s AND %(end)s
              AND {product_filter}""",
        params,
    ).fetchone()

    defects = conn.execute(
        f"""SELECT d.issue_type, COALESCE(SUM(d.quantity), 0)::int AS units,
                   COALESCE(SUM(d.quantity * d.unit_cost), 0)::numeric(14,2) AS value
            FROM defect_logs d JOIN products p ON p.product_id = d.product_id
            WHERE d.incident_date BETWEEN %(start)s AND %(end)s AND {product_filter}
            GROUP BY d.issue_type""",
        params,
    ).fetchall()
    defect_by_type = {d["issue_type"]: d for d in defects}
    issue_types = list(ISSUE_TYPES)

    buckets, weekly = _movement_buckets(conn, start, end, params, product_filter, include_trend)
    low_now = conn.execute(
        f"SELECT COUNT(*)::int AS n FROM products p WHERE p.is_active AND p.stock_status <> 'Healthy' AND {product_filter}",
        params,
    ).fetchone()["n"]

    purchase = conn.execute(
        """SELECT status, COUNT(*)::int AS orders, COALESCE(SUM(total_amount), 0)::numeric(14,2) AS value
           FROM purchase_orders WHERE order_date BETWEEN %(start)s AND %(end)s GROUP BY status""",
        params,
    ).fetchall()

    inventory_value = sum((v["value"] for v in valuation), Decimal("0"))
    units_in_stock = conn.execute(
        f"""SELECT COALESCE(SUM(p.quantity_in_stock), 0)::bigint AS n FROM products p
            WHERE p.is_active AND {product_filter}""",
        params,
    ).fetchone()["n"]
    return {
        "range": range_key,
        "start": start.isoformat(),
        "end": end.isoformat(),
        "weekly": weekly,
        "snapshot_at": snapshot_at,
        "kpis": {
            "inventory_value": inventory_value,
            "units_in_stock": units_in_stock,
            "stock_in": totals["stock_in"],
            "stock_out": totals["stock_out"],
            "defect_value": sum((d["value"] for d in defects), Decimal("0")),
            "defect_units": sum(d["units"] for d in defects),
            "sales_revenue": sales["revenue"],
            "cost_of_goods": sales["cost_of_goods"],
            "gross_profit": sales["revenue"] - sales["cost_of_goods"],
            "sale_count": sales["sale_count"],
        },
        "valuation": valuation,
        "buckets": buckets,
        "low_now": low_now,
        "defects": [{"issue_type": t, "units": defect_by_type.get(t, {}).get("units", 0)} for t in issue_types],
        "purchase_orders": purchase,
    }


def _totals(conn, params):
    return conn.execute(
        f"""SELECT COALESCE(SUM(m.quantity_change) FILTER (WHERE m.movement_type IN {STOCK_IN_SQL}), 0)::int AS stock_in,
                   COALESCE(-SUM(m.quantity_change) FILTER (WHERE m.movement_type = 'Sale recorded'), 0)::int AS stock_out
            FROM stock_movements m JOIN products p ON p.product_id = m.product_id
            JOIN users u ON u.user_id = m.created_by
            WHERE (m.moved_at AT TIME ZONE 'Asia/Manila')::date BETWEEN %(start)s AND %(end)s AND {MOVEMENT_FILTER}""",
        params,
    ).fetchone()


def _movement_buckets(conn, start, end, params, product_filter, include_trend):
    """Daily (or weekly for long ranges) stock in / out plus the reconstructed low-stock count."""
    daily = conn.execute(
        f"""SELECT (m.moved_at AT TIME ZONE 'Asia/Manila')::date AS day,
                   COALESCE(SUM(m.quantity_change) FILTER (WHERE m.movement_type IN {STOCK_IN_SQL}), 0)::int AS stock_in,
                   COALESCE(-SUM(m.quantity_change) FILTER (WHERE m.movement_type = 'Sale recorded'), 0)::int AS stock_out
            FROM stock_movements m JOIN products p ON p.product_id = m.product_id
            JOIN users u ON u.user_id = m.created_by
            WHERE (m.moved_at AT TIME ZONE 'Asia/Manila')::date BETWEEN %(start)s AND %(end)s AND {MOVEMENT_FILTER}
            GROUP BY 1""",
        params,
    ).fetchall()
    by_day = {r["day"]: r for r in daily}
    low_by_day = low_stock_history(conn, start, end, params, product_filter) if include_trend else {}

    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    size = 7 if len(days) > 31 else 1
    out = []
    for i in range(0, len(days), size):
        chunk = days[i:i + size]
        out.append({
            "label": chunk[0].isoformat(),
            "stock_in": sum(by_day[d]["stock_in"] for d in chunk if d in by_day),
            "stock_out": sum(by_day[d]["stock_out"] for d in chunk if d in by_day),
            "low": low_by_day.get(chunk[-1], 0),
        })
    return out, size == 7


def low_stock_history(conn, start, end, params, product_filter):
    """Number of active products below their minimum at the end of each day.

    Balances are rebuilt backwards from today's quantity using the movement ledger,
    so the trend is derived from real history rather than invented figures.
    """
    products = conn.execute(
        f"""SELECT p.product_id, p.quantity_in_stock, p.minimum_stock, p.created_at
            FROM products p WHERE p.is_active AND {product_filter}""",
        params,
    ).fetchall()
    if not products:
        return {}
    changes = conn.execute(
        f"""SELECT m.product_id, (m.moved_at AT TIME ZONE 'Asia/Manila')::date AS day, SUM(m.quantity_change)::int AS net
            FROM stock_movements m JOIN products p ON p.product_id = m.product_id
            WHERE p.is_active AND {product_filter} AND (m.moved_at AT TIME ZONE 'Asia/Manila')::date > %(start)s
            GROUP BY 1, 2""",
        params,
    ).fetchall()
    first_day = {r["product_id"]: r["first"] for r in conn.execute(
        "SELECT product_id, MIN((moved_at AT TIME ZONE 'Asia/Manila')::date) AS first FROM stock_movements GROUP BY 1"
    ).fetchall()}
    net = defaultdict(dict)
    for r in changes:
        net[r["product_id"]][r["day"]] = r["net"]
    today = today_manila()
    result = defaultdict(int)
    for p in products:
        balance = p["quantity_in_stock"]
        day = today
        known_from = first_day.get(p["product_id"], p["created_at"].astimezone(MANILA).date())
        # walk backwards: balance at end of `day`
        while day >= start:
            if day <= end and day >= known_from and balance < p["minimum_stock"]:
                result[day] += 1
            balance -= net[p["product_id"]].get(day, 0)
            day -= timedelta(days=1)
    return dict(result)


def purchase_order_rows(conn, start, end):
    return conn.execute(
        """SELECT po.po_number, s.supplier_name, po.status, po.order_date, po.expected_delivery_date,
                  (SELECT COUNT(*) FROM purchase_order_items i WHERE i.po_id = po.po_id)::int AS items,
                  po.total_amount, cu.full_name AS created_by, au.full_name AS approved_by, po.approved_at, po.sent_at,
                  po.received_at
           FROM purchase_orders po JOIN suppliers s ON s.supplier_id = po.supplier_id
           JOIN users cu ON cu.user_id = po.created_by LEFT JOIN users au ON au.user_id = po.approved_by
           WHERE po.order_date BETWEEN %s AND %s ORDER BY po.order_date DESC, po.po_id DESC""",
        (start, end),
    ).fetchall()


def delivery_rows(conn, start, end):
    return conn.execute(
        """SELECT d.delivery_reference, d.receipt_number, d.source, po.po_number, s.supplier_name, d.status,
                  d.expected_date, d.received_date, u.full_name AS received_by,
                  COALESCE(SUM(di.ordered_qty), 0)::int AS ordered_qty, COALESCE(SUM(di.accepted_qty), 0)::int AS accepted_qty,
                  COALESCE(SUM(di.damaged_qty), 0)::int AS damaged_qty, COALESCE(SUM(di.missing_qty), 0)::int AS missing_qty,
                  d.direct_reason
           FROM deliveries d JOIN suppliers s ON s.supplier_id = d.supplier_id
           LEFT JOIN purchase_orders po ON po.po_id = d.po_id
           LEFT JOIN users u ON u.user_id = d.received_by
           LEFT JOIN delivery_inspections di ON di.delivery_id = d.delivery_id
           WHERE d.status = 'Received' AND d.received_date BETWEEN %s AND %s
           GROUP BY d.delivery_id, po.po_number, s.supplier_name, u.full_name
           ORDER BY d.received_date DESC, d.received_at DESC, d.delivery_id DESC""",
        (start, end),
    ).fetchall()


def defect_rows(conn, start, end):
    return conn.execute(
        """SELECT d.issue_code, d.incident_date, d.source, p.sku, p.product_name, d.issue_type, d.issue_other,
                  d.quantity, d.unit_cost,
                  (d.quantity * d.unit_cost)::numeric(14,2) AS loss_value, d.status, d.resolution_type,
                  CASE WHEN d.stock_deducted THEN -d.quantity ELSE 0 END AS stock_effect,
                  lu.full_name AS logged_by, d.issue_notes
           FROM defect_logs d JOIN products p ON p.product_id = d.product_id JOIN users lu ON lu.user_id = d.logged_by
           WHERE d.incident_date BETWEEN %s AND %s ORDER BY d.incident_date DESC, d.defect_id DESC""",
        (start, end),
    ).fetchall()


def low_stock_rows(conn):
    return conn.execute(
        """SELECT p.sku, p.product_name, p.category, p.quantity_in_stock, p.minimum_stock, p.critical_threshold,
                  p.stock_status, s.supplier_name, p.unit_cost
           FROM products p LEFT JOIN suppliers s ON s.supplier_id = p.supplier_id
           WHERE p.is_active AND p.stock_status <> 'Healthy'
           ORDER BY CASE p.stock_status WHEN 'Out of stock' THEN 0 WHEN 'Critical' THEN 1 ELSE 2 END, p.product_name"""
    ).fetchall()


def sales_rows(conn, start, end):
    return conn.execute(
        """SELECT s.sale_number, s.sold_at, p.sku, p.product_name, si.quantity, si.unit_price, si.line_total,
                  (si.quantity * si.unit_cost)::numeric(14,2) AS cost, (si.line_total - si.quantity * si.unit_cost)::numeric(14,2) AS gross_profit,
                  s.payment_method, u.full_name AS sold_by
           FROM sales s JOIN sale_items si ON si.sale_id = s.sale_id JOIN products p ON p.product_id = si.product_id
           JOIN users u ON u.user_id = s.sold_by
           WHERE s.status = 'Confirmed' AND (s.sold_at AT TIME ZONE 'Asia/Manila')::date BETWEEN %s AND %s
           ORDER BY s.sold_at DESC, s.sale_id DESC""",
        (start, end),
    ).fetchall()


def valuation_rows(conn):
    return conn.execute(
        """SELECT p.sku, p.product_name, p.category, c.display_group, p.quantity_in_stock, p.unit_cost, p.unit_price,
                  (p.quantity_in_stock * p.unit_cost)::numeric(14,2) AS value_at_cost,
                  (p.quantity_in_stock * p.unit_price)::numeric(14,2) AS value_at_price
           FROM products p JOIN product_categories c ON c.category_name = p.category
           WHERE p.is_active ORDER BY c.sort_order, p.product_name"""
    ).fetchall()
