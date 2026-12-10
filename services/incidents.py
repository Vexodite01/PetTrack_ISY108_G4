"""
Defective / missing incident service.

Two incident sources are handled differently:

* Delivery inspection  - created by procurement.receive_*; the units were never
  added to available stock, so nothing is deducted now or at write-off.
* Existing inventory   - logged from the Defective / Missing page; the affected
  quantity is removed from available stock exactly once, when the incident is
  saved (enforced by a unique index on stock_movements(defect_id, movement_type)).

Resolution (Owner only, see services/permissions.py) never re-deducts stock:

  Resolved · Replacement       supplier sent replacement units -> stock +qty
  Resolved · Credit            supplier credit (financial only) -> no stock change
  Resolved · Returned to stock item found / still sellable -> stock +qty
                               (existing-inventory incidents only)
  Written Off                  confirmed loss (financial only) -> no stock change
"""
from . import inventory
from .common import (
    Conflict, NotFound, ValidationError, audit, parse_date, parse_int, parse_request_id, parse_text,
    today_manila,
)

INVENTORY_ISSUE_TYPES = ("Damaged in Delivery", "Expired", "Missing", "Pest Damage", "Broken", "Other")
ISSUE_TYPES = INVENTORY_ISSUE_TYPES                  # every type used in filters and reports
OTHER_MAX = 120                                      # "Specify issue" length (defect_logs.issue_other)
RESOLUTION_TYPES = ("Replacement", "Credit", "Returned to stock")


def _lock_defect(conn, defect_id):
    row = conn.execute("SELECT * FROM defect_logs WHERE defect_id = %s FOR UPDATE", (defect_id,)).fetchone()
    if row is None:
        raise NotFound("That incident was not found.")
    return row


def log_inventory_defect(conn, user, data, ip=None):
    errors = {}
    product_id = parse_int(data.get("product_id"), "product_id", errors, minimum=1, label="a product")
    quantity = parse_int(data.get("quantity"), "quantity", errors, minimum=1, maximum=100000,
                         label="an affected quantity of at least 1")
    issue_type = data.get("issue_type")
    if issue_type not in INVENTORY_ISSUE_TYPES:
        errors["issue_type"] = "Please choose an issue type."
    issue_other = None
    if issue_type == "Other":
        # "Other" must say what happened; it never creates a new reporting category.
        issue_other = parse_text(data.get("issue_other"), "issue_other", errors, OTHER_MAX, required=True,
                                 label="a short description of the issue")
    incident_date = parse_date(data.get("incident_date"), "incident_date", errors)
    if incident_date and incident_date > today_manila():
        errors["incident_date"] = "Incident date cannot be in the future."
    notes = parse_text(data.get("issue_notes"), "issue_notes", errors, 200)
    request_id = parse_request_id(data.get("request_id"))
    if errors:
        first = next(iter(errors.values()))
        raise ValidationError(first if len(errors) == 1 else "Please correct the highlighted fields.", errors)

    if request_id:
        existing = conn.execute("SELECT defect_id FROM defect_logs WHERE client_request_id = %s",
                                (request_id,)).fetchone()
        if existing:
            return {**get_defect(conn, existing["defect_id"]), "replayed": True}

    product = inventory.lock_product(conn, product_id)
    if quantity > product["quantity_in_stock"]:
        available = product["quantity_in_stock"]
        raise inventory.InsufficientStock(
            f"Only {available} unit{'s' if available != 1 else ''} available in stock for {product['product_name']}.",
            {"quantity": f"Only {available} available."})
    defect = conn.execute(
        """INSERT INTO defect_logs (source, product_id, issue_type, issue_other, quantity, unit_cost, issue_notes,
                                    incident_date, stock_deducted, logged_by, client_request_id)
           VALUES ('Existing inventory', %s, %s, %s, %s, %s, %s, %s, TRUE, %s, %s)
           RETURNING defect_id, issue_code""",
        (product_id, issue_type, issue_other, quantity, product["unit_cost"], notes, incident_date, user["user_id"],
         request_id),
    ).fetchone()
    result = inventory.apply_movement(
        conn, product_id=product_id, change=-quantity, movement_type="Inventory defect", user_id=user["user_id"],
        reference_code=defect["issue_code"], reason=f"Other: {issue_other}" if issue_other else issue_type,
        defect_id=defect["defect_id"],
    )
    conn.execute(
        """INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by)
           VALUES (%s, %s, 'Issue logged and stock deducted', %s)""",
        (defect["defect_id"], incident_date, user["user_id"]),
    )
    audit(conn, user, "incident.log", "defect", defect["issue_code"],
          {"sku": product["sku"], "quantity": quantity, "issue_type": issue_type, "issue_other": issue_other}, ip)
    return {**get_defect(conn, defect["defect_id"]), "available_after": result["balance_after"], "replayed": False}


def resolve_defect(conn, user, defect_id, resolution_type, notes=None, ip=None):
    errors = {}
    if resolution_type not in RESOLUTION_TYPES:
        errors["resolution_type"] = "Choose a resolution method."
    notes = parse_text(notes, "resolution_notes", errors, 300)
    if errors:
        raise ValidationError(next(iter(errors.values())), errors)
    defect = _lock_defect(conn, defect_id)
    if defect["status"] != "Open":
        raise Conflict(f"{defect['issue_code']} is already {defect['status']}.")
    if resolution_type == "Returned to stock" and defect["source"] != "Existing inventory":
        raise ValidationError("Choose a resolution available for delivery issues. "
                              "Use Replacement when the supplier sends new units.")
    if resolution_type in ("Replacement", "Returned to stock"):
        inventory.apply_movement(
            conn, product_id=defect["product_id"], change=defect["quantity"],
            movement_type="Replacement received" if resolution_type == "Replacement" else "Returned to stock",
            user_id=user["user_id"], reference_code=defect["issue_code"], reason=notes or resolution_type,
            defect_id=defect_id,
        )
    summary = notes or f"{resolution_type} recorded by {user['full_name']}."
    conn.execute(
        """UPDATE defect_logs SET status = 'Resolved', resolution_type = %s, resolution_notes = %s,
                  resolved_by = %s, resolved_at = NOW()
           WHERE defect_id = %s""",
        (resolution_type, summary, user["user_id"], defect_id),
    )
    conn.execute(
        """INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by)
           VALUES (%s, %s, %s, %s)""",
        (defect_id, today_manila(), f"Resolved: {resolution_type}", user["user_id"]),
    )
    audit(conn, user, "incident.resolve", "defect", defect["issue_code"],
          {"resolution_type": resolution_type, "quantity": defect["quantity"]}, ip)
    return get_defect(conn, defect_id)


def write_off_defect(conn, user, defect_id, notes=None, ip=None):
    errors = {}
    notes = parse_text(notes, "resolution_notes", errors, 300)
    if errors:
        raise ValidationError(next(iter(errors.values())), errors)
    defect = _lock_defect(conn, defect_id)
    if defect["status"] != "Open":
        raise Conflict(f"{defect['issue_code']} is already {defect['status']}.")
    # No stock movement: existing-inventory units were already deducted when logged,
    # delivery units were never stocked. A write-off only confirms the financial loss.
    conn.execute(
        """UPDATE defect_logs SET status = 'Written Off', resolution_type = NULL, resolution_notes = %s,
                  resolved_by = %s, resolved_at = NOW()
           WHERE defect_id = %s""",
        (notes or f"Written off as a confirmed loss by {user['full_name']}.", user["user_id"], defect_id),
    )
    conn.execute(
        """INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by)
           VALUES (%s, %s, 'Written off', %s)""",
        (defect_id, today_manila(), user["user_id"]),
    )
    audit(conn, user, "incident.write_off", "defect", defect["issue_code"],
          {"quantity": defect["quantity"], "loss": str(defect["quantity"] * defect["unit_cost"])}, ip)
    return get_defect(conn, defect_id)


def add_followup(conn, user, defect_id, action, ip=None):
    errors = {}
    action = parse_text(action, "action", errors, 200, required=True, label="a follow-up note")
    if errors:
        raise ValidationError(next(iter(errors.values())), errors)
    defect = _lock_defect(conn, defect_id)
    if defect["status"] != "Open":
        raise Conflict(f"{defect['issue_code']} is already {defect['status']}.")
    conn.execute(
        """INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by) VALUES (%s, %s, %s, %s)""",
        (defect_id, today_manila(), action, user["user_id"]),
    )
    return get_defect(conn, defect_id)


DEFECT_SQL = """
    SELECT d.defect_id, d.issue_code, d.source, d.delivery_id, d.product_id, d.issue_type, d.issue_other,
           d.quantity, d.unit_cost,
           (d.quantity * d.unit_cost)::numeric(14,2) AS loss_value, d.issue_notes, d.incident_date, d.stock_deducted,
           d.status, d.resolution_type, d.resolution_notes, d.resolved_at, d.logged_at,
           p.sku, p.product_name, p.quantity_in_stock,
           lu.full_name AS logged_by_name, lu.role AS logged_by_role,
           ru.full_name AS resolved_by_name, ru.role AS resolved_by_role,
           dl.delivery_reference, dl.receipt_number, po.po_number, s.supplier_name
    FROM defect_logs d
    JOIN products p ON p.product_id = d.product_id
    JOIN users lu ON lu.user_id = d.logged_by
    LEFT JOIN users ru ON ru.user_id = d.resolved_by
    LEFT JOIN deliveries dl ON dl.delivery_id = d.delivery_id
    LEFT JOIN purchase_orders po ON po.po_id = dl.po_id
    LEFT JOIN suppliers s ON s.supplier_id = COALESCE(dl.supplier_id, p.supplier_id)
"""


def list_defects(conn):
    return conn.execute(DEFECT_SQL + " ORDER BY d.incident_date DESC, d.defect_id DESC").fetchall()


def get_defect(conn, defect_id):
    row = conn.execute(DEFECT_SQL + " WHERE d.defect_id = %s", (defect_id,)).fetchone()
    if row is None:
        raise NotFound("That incident was not found.")
    row = dict(row)
    row["followups"] = conn.execute(
        """SELECT f.followed_up_on, f.action, u.full_name FROM defect_followups f JOIN users u ON u.user_id = f.created_by
           WHERE f.defect_id = %s ORDER BY f.followup_id""",
        (defect_id,),
    ).fetchall()
    return row
