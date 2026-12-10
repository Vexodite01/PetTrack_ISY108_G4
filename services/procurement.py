"""
Procurement service: purchase orders and delivery receiving.

Purchase order lifecycle (see docs/BUSINESS_PROCESS_ALIGNMENT.md and the selected BPMD):

    Pending Approval --approve--> Approved --mark sent--> Awaiting Delivery --receive--> Received
           |
           +--reject--> Rejected

V5.1: an order must be marked as sent to the supplier (Owner confirms it really was sent, outside
PetTrack) before its delivery can be received. Approved-but-not-sent orders can no longer be
received directly. Printing or downloading the purchase order document never marks it as sent.

Receiving is one database transaction: the delivery, the inspection lines,
discrepancy incidents, the stock-in movements and the PO status are saved
together or not at all. The purchase order row is locked first, so a second
"Confirm stock in" (double click, refresh, another device) waits and then
finds the order already Received.
"""
from psycopg import errors as pg_errors

from . import inventory
from .common import (
    Conflict, NotFound, ValidationError, audit, parse_date, parse_int, parse_request_id, parse_text,
    today_manila,
)

RECEIVABLE = ("Awaiting Delivery",)                 # V5.1: only orders confirmed as sent
DOCUMENT_STATUSES = ("Approved", "Awaiting Delivery", "Received")   # official PO document available


# --------------------------------------------------------------------------- helpers

def _lock_po(conn, po_id=None, po_number=None):
    if po_id is not None:
        row = conn.execute("SELECT * FROM purchase_orders WHERE po_id = %s FOR UPDATE", (po_id,)).fetchone()
    else:
        row = conn.execute("SELECT * FROM purchase_orders WHERE po_number = %s FOR UPDATE",
                           ((po_number or "").upper(),)).fetchone()
    if row is None:
        raise NotFound("That purchase order was not found.")
    return row


def _history(conn, po_id, from_status, to_status, user, note=None):
    conn.execute(
        """INSERT INTO po_status_history (po_id, from_status, to_status, note, changed_by)
           VALUES (%s, %s, %s, %s, %s)""",
        (po_id, from_status, to_status, note, user["user_id"]),
    )


def _new_delivery_reference(conn):
    return conn.execute(
        """SELECT 'DR-' || to_char(NOW() AT TIME ZONE 'Asia/Manila', 'YYYY') || '-' ||
                  lpad(nextval('delivery_ref_seq')::text, 3, '0') AS ref"""
    ).fetchone()["ref"]


def _new_receipt_number(conn):
    return conn.execute("SELECT 'RCV-' || nextval('receipt_number_seq') AS n").fetchone()["n"]


# --------------------------------------------------------------------------- create / approve / reject / send

def create_purchase_order(conn, user, data, ip=None):
    errors = {}
    supplier_id = parse_int(data.get("supplier_id"), "supplier_id", errors, minimum=1, label="a supplier")
    expected = parse_date(data.get("expected_delivery_date"), "expected_delivery_date", errors)
    notes = parse_text(data.get("notes"), "notes", errors, 500)
    request_id = parse_request_id(data.get("request_id"))
    raw_items = data.get("items") or []
    today = today_manila()
    if expected and expected < today:
        errors["expected_delivery_date"] = "Expected delivery cannot be before the order date."
    if not isinstance(raw_items, list) or not raw_items:
        errors["items"] = "Add at least one item."
        raw_items = []
    items, seen = [], set()
    for i, item in enumerate(raw_items):
        pid = parse_int(item.get("product_id"), f"items.{i}.product_id", errors, minimum=1, label="a product")
        qty = parse_int(item.get("quantity"), f"items.{i}.quantity", errors, minimum=1, maximum=100000,
                        label="a quantity of at least 1")
        if pid in seen:
            errors[f"items.{i}.product_id"] = "Each product can appear only once."
        seen.add(pid)
        items.append((pid, qty))
    if errors:
        first = next(iter(errors.values()))
        raise ValidationError(first if len(errors) == 1 else "Please correct the order details.", errors)

    if request_id:
        existing = conn.execute("SELECT po_id FROM purchase_orders WHERE client_request_id = %s",
                                (request_id,)).fetchone()
        if existing:
            return get_purchase_order(conn, existing["po_id"])

    supplier = conn.execute("SELECT supplier_id, supplier_name, is_active FROM suppliers WHERE supplier_id = %s",
                            (supplier_id,)).fetchone()
    if not supplier or not supplier["is_active"]:
        raise ValidationError("Choose an active supplier.", {"supplier_id": "Choose an active supplier."})

    # Unit costs come from the product master on the server, never from the browser.
    products = {}
    for pid, _qty in items:
        row = conn.execute("SELECT product_id, product_name, unit_cost, is_active FROM products WHERE product_id = %s",
                           (pid,)).fetchone()
        if not row or not row["is_active"]:
            raise ValidationError("Select an active product for every line item.")
        products[pid] = row

    try:
        po = conn.execute(
            """INSERT INTO purchase_orders (supplier_id, status, order_date, expected_delivery_date, notes,
                                            created_by, client_request_id)
               VALUES (%s, 'Pending Approval', %s, %s, %s, %s, %s) RETURNING po_id, po_number""",
            (supplier_id, today, expected, notes, user["user_id"], request_id),
        ).fetchone()
    except pg_errors.UniqueViolation as exc:
        if exc.diag.constraint_name == "uq_purchase_orders_request":
            raise Conflict("This purchase order was already submitted.")
        raise
    for pid, qty in items:
        conn.execute(
            """INSERT INTO purchase_order_items (po_id, product_id, quantity_ordered, unit_cost)
               VALUES (%s, %s, %s, %s)""",
            (po["po_id"], pid, qty, products[pid]["unit_cost"]),
        )
    conn.execute(
        """UPDATE purchase_orders SET total_amount =
               (SELECT COALESCE(SUM(line_total), 0) FROM purchase_order_items WHERE po_id = %s)
           WHERE po_id = %s""",
        (po["po_id"], po["po_id"]),
    )
    _history(conn, po["po_id"], None, "Pending Approval", user, f"Submitted by {user['full_name']}")
    audit(conn, user, "po.create", "purchase_order", po["po_number"], {"items": len(items)}, ip)
    return get_purchase_order(conn, po["po_id"])


def approve_purchase_order(conn, user, po_id, ip=None):
    po = _lock_po(conn, po_id)
    if po["status"] != "Pending Approval":
        raise Conflict(f"{po['po_number']} is already {po['status']}.")
    conn.execute(
        """UPDATE purchase_orders SET status = 'Approved', approved_by = %s, approved_at = NOW(), updated_at = NOW()
           WHERE po_id = %s""",
        (user["user_id"], po_id),
    )
    _history(conn, po_id, po["status"], "Approved", user, f"Approved by {user['full_name']}")
    audit(conn, user, "po.approve", "purchase_order", po["po_number"], {"total": str(po["total_amount"])}, ip)
    return get_purchase_order(conn, po_id)


def reject_purchase_order(conn, user, po_id, reason=None, ip=None):
    errors = {}
    reason = parse_text(reason, "reason", errors, 255)
    if errors:
        raise ValidationError("Please shorten the reason.", errors)
    po = _lock_po(conn, po_id)
    if po["status"] != "Pending Approval":
        raise Conflict(f"{po['po_number']} is already {po['status']}.")
    conn.execute(
        """UPDATE purchase_orders SET status = 'Rejected', rejected_by = %s, rejected_at = NOW(),
                  rejection_reason = %s, updated_at = NOW()
           WHERE po_id = %s""",
        (user["user_id"], reason, po_id),
    )
    _history(conn, po_id, po["status"], "Rejected", user,
             f"Rejected by {user['full_name']}" + (f": {reason}" if reason else ""))
    audit(conn, user, "po.reject", "purchase_order", po["po_number"], {"reason": reason}, ip)
    return get_purchase_order(conn, po_id)


def mark_purchase_order_sent(conn, user, po_id, ip=None):
    """Record that the owner sent the approved order to the supplier (phone, email, Messenger...).

    PetTrack does not transmit orders itself; this only records a real-world action
    confirmed by the user, and creates the pending delivery record.
    """
    po = _lock_po(conn, po_id)
    if po["status"] != "Approved":
        raise Conflict(f"Only approved orders can be marked as sent. {po['po_number']} is {po['status']}.")
    conn.execute(
        """UPDATE purchase_orders SET status = 'Awaiting Delivery', sent_by = %s, sent_at = NOW(), updated_at = NOW()
           WHERE po_id = %s""",
        (user["user_id"], po_id),
    )
    existing = conn.execute("SELECT delivery_id FROM deliveries WHERE po_id = %s", (po_id,)).fetchone()
    if not existing:
        conn.execute(
            """INSERT INTO deliveries (delivery_reference, source, po_id, supplier_id, status, expected_date, created_by)
               VALUES (%s, 'Purchase order', %s, %s, 'Pending', %s, %s)""",
            (_new_delivery_reference(conn), po_id, po["supplier_id"], po["expected_delivery_date"], user["user_id"]),
        )
    _history(conn, po_id, po["status"], "Awaiting Delivery", user,
             f"Confirmed as sent to the supplier by {user['full_name']}")
    audit(conn, user, "po.send", "purchase_order", po["po_number"], {"confirmed_by_user": True}, ip)
    return get_purchase_order(conn, po_id)


# --------------------------------------------------------------------------- receiving

def _validate_lines(raw_lines, expected_items, errors, direct=False):
    """Check accepted + damaged + missing = ordered for every line."""
    lines = []
    for i, raw in enumerate(raw_lines):
        key = f"lines.{i}"
        pid = parse_int(raw.get("product_id"), f"{key}.product_id", errors, minimum=1, label="a product")
        if direct:
            ordered = parse_int(raw.get("ordered_qty"), f"{key}.ordered_qty", errors, minimum=1, maximum=100000,
                                label="a quantity of at least 1")
        else:
            ordered = expected_items.get(pid, {}).get("quantity_ordered") if pid else None
        accepted = parse_int(raw.get("accepted_qty"), f"{key}.accepted_qty", errors, minimum=0, maximum=100000)
        damaged = parse_int(raw.get("damaged_qty", 0), f"{key}.damaged_qty", errors, minimum=0, maximum=100000)
        missing = parse_int(raw.get("missing_qty", 0), f"{key}.missing_qty", errors, minimum=0, maximum=100000)
        notes = parse_text(raw.get("line_notes"), f"{key}.line_notes", errors, 300)
        if None not in (ordered, accepted, damaged, missing) and accepted + damaged + missing != ordered:
            errors[f"{key}.accepted_qty"] = "Accepted + damaged + missing must equal the ordered quantity."
        lines.append({"product_id": pid, "ordered_qty": ordered, "accepted_qty": accepted,
                      "damaged_qty": damaged, "missing_qty": missing, "line_notes": notes})
    return lines


def _record_lines(conn, user, delivery, lines, po_items, reference, receipt_number, movement_type, incident_date):
    """Insert inspection rows, stock-in movements and discrepancy incidents for one delivery."""
    results = []
    for line in sorted(lines, key=lambda l: l["product_id"]):          # fixed lock order
        product = inventory.lock_product(conn, line["product_id"])
        inspection = conn.execute(
            """INSERT INTO delivery_inspections (delivery_id, po_item_id, product_id, ordered_qty, accepted_qty,
                                                 damaged_qty, missing_qty, line_notes)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING inspection_id""",
            (delivery["delivery_id"], (po_items.get(line["product_id"]) or {}).get("po_item_id"), line["product_id"],
             line["ordered_qty"], line["accepted_qty"], line["damaged_qty"], line["missing_qty"], line["line_notes"]),
        ).fetchone()
        balance = product["quantity_in_stock"]
        if line["accepted_qty"] > 0:
            balance = inventory.apply_movement(
                conn, product_id=line["product_id"], change=line["accepted_qty"], movement_type=movement_type,
                user_id=user["user_id"], reference_code=receipt_number, delivery_id=delivery["delivery_id"],
            )["balance_after"]
        # Discrepant units were never added to stock, so incidents for them do NOT deduct stock.
        for issue_type, qty, note in (
            ("Damaged in Delivery", line["damaged_qty"], f"{line['damaged_qty']} unit(s) damaged on arrival ({reference})."),
            ("Missing", line["missing_qty"], f"{line['missing_qty']} unit(s) missing from the delivery ({reference})."),
        ):
            if qty > 0:
                defect = conn.execute(
                    """INSERT INTO defect_logs (source, delivery_id, inspection_id, product_id, issue_type, quantity,
                                                unit_cost, issue_notes, incident_date, stock_deducted, logged_by)
                       VALUES ('Delivery inspection', %s, %s, %s, %s, %s, %s, %s, %s, FALSE, %s)
                       RETURNING defect_id, issue_code""",
                    (delivery["delivery_id"], inspection["inspection_id"], line["product_id"], issue_type, qty,
                     product["unit_cost"], (line["line_notes"] + " " if line["line_notes"] else "") + note,
                     incident_date, user["user_id"]),
                ).fetchone()
                conn.execute(
                    """INSERT INTO defect_followups (defect_id, followed_up_on, action, created_by)
                       VALUES (%s, %s, 'Issue logged during receipt', %s)""",
                    (defect["defect_id"], incident_date, user["user_id"]),
                )
        results.append({**line, "product_name": product["product_name"], "sku": product["sku"],
                        "stock_before": product["quantity_in_stock"], "stock_after": balance})
    return results


def receive_purchase_order(conn, user, po_id, data, ip=None):
    errors = {}
    received_date = parse_date(data.get("received_date"), "received_date", errors)
    notes = parse_text(data.get("inspection_notes"), "inspection_notes", errors, 1000)
    if received_date and received_date > today_manila():
        errors["received_date"] = "Received date cannot be in the future."
    if not data.get("inspection_confirmed"):
        errors["inspection_confirmed"] = "Please confirm you have checked this shipment before stocking in."

    po = _lock_po(conn, po_id)                         # serialises concurrent confirmations
    if po["status"] == "Received":
        raise Conflict(f"{po['po_number']} has already been received.")
    if po["status"] == "Approved":
        raise Conflict(f"{po['po_number']} is approved but has not been marked as sent to the supplier yet. "
                       "The owner must confirm it was sent before the delivery can be received.")
    if po["status"] not in RECEIVABLE:
        raise Conflict(f"{po['po_number']} is {po['status']} and cannot be received.")
    if received_date and received_date < po["order_date"]:
        errors["received_date"] = "Received date cannot be before the order date."

    items = conn.execute("SELECT po_item_id, product_id, quantity_ordered FROM purchase_order_items WHERE po_id = %s",
                         (po_id,)).fetchall()
    by_product = {i["product_id"]: i for i in items}
    raw_lines = data.get("lines") or []
    lines = _validate_lines(raw_lines, by_product, errors)
    if sorted(l["product_id"] for l in lines if l["product_id"]) != sorted(by_product):
        errors["lines"] = "Inspect every product on the purchase order exactly once."
    if errors:
        first = next(iter(errors.values()))
        raise ValidationError(first if len(errors) == 1 else "Please correct the highlighted fields.", errors)

    delivery = conn.execute("SELECT * FROM deliveries WHERE po_id = %s FOR UPDATE", (po_id,)).fetchone()
    if delivery and delivery["status"] == "Received":
        raise Conflict(f"{po['po_number']} has already been received.")
    receipt_number = _new_receipt_number(conn)
    if delivery is None:
        delivery = conn.execute(
            """INSERT INTO deliveries (delivery_reference, source, po_id, supplier_id, status, expected_date, created_by)
               VALUES (%s, 'Purchase order', %s, %s, 'Pending', %s, %s) RETURNING *""",
            (_new_delivery_reference(conn), po_id, po["supplier_id"], po["expected_delivery_date"], user["user_id"]),
        ).fetchone()
    conn.execute(
        """UPDATE deliveries SET status = 'Received', received_date = %s, received_at = NOW(), received_by = %s,
                  inspected_by = %s, inspection_notes = %s, receipt_number = %s
           WHERE delivery_id = %s""",
        (received_date, user["user_id"], user["user_id"], notes, receipt_number, delivery["delivery_id"]),
    )
    results = _record_lines(conn, user, delivery, lines, by_product, po["po_number"], receipt_number,
                            "Delivery received", received_date)
    conn.execute("UPDATE purchase_orders SET status = 'Received', received_at = NOW(), updated_at = NOW() WHERE po_id = %s",
                 (po_id,))
    _history(conn, po_id, po["status"], "Received", user, "Received and inspected")
    totals = _totals(results)
    audit(conn, user, "delivery.confirm", "delivery", delivery["delivery_reference"],
          {"po_number": po["po_number"], "receipt_number": receipt_number, **totals}, ip)
    supplier = conn.execute("SELECT supplier_name FROM suppliers WHERE supplier_id = %s", (po["supplier_id"],)).fetchone()
    return {"po_number": po["po_number"], "supplier_name": supplier["supplier_name"], "receipt_number": receipt_number,
            "delivery_reference": delivery["delivery_reference"], "is_direct": False, "lines": results, **totals}


def direct_stock_in(conn, user, data, ip=None):
    """PROVISIONAL rule: stock in without a purchase order (Owner only by default).

    Requires a supplier/source, a documented reason and the same inspection
    quantities as a normal delivery, and leaves the same audit trail.
    """
    errors = {}
    supplier_id = parse_int(data.get("supplier_id"), "supplier_id", errors, minimum=1, label="a supplier")
    received_date = parse_date(data.get("received_date"), "received_date", errors)
    reason = parse_text(data.get("direct_reason"), "direct_reason", errors, 300, required=True,
                        label="the reason for receiving stock without a purchase order")
    notes = parse_text(data.get("inspection_notes"), "inspection_notes", errors, 1000)
    request_id = parse_request_id(data.get("request_id"))
    if received_date and received_date > today_manila():
        errors["received_date"] = "Received date cannot be in the future."
    if not data.get("inspection_confirmed"):
        errors["inspection_confirmed"] = "Please confirm you have checked this shipment before stocking in."
    raw_lines = data.get("lines") or []
    if not raw_lines:
        errors["lines"] = "Choose a product and a quantity for every item."
    lines = _validate_lines(raw_lines, {}, errors, direct=True)
    pids = [l["product_id"] for l in lines if l["product_id"]]
    if len(pids) != len(set(pids)):
        errors["lines"] = "Each product can appear only once."
    if errors:
        first = next(iter(errors.values()))
        raise ValidationError(first if len(errors) == 1 else "Please correct the highlighted fields.", errors)
    if request_id:
        existing = conn.execute("SELECT delivery_id FROM deliveries WHERE client_request_id = %s", (request_id,)).fetchone()
        if existing:
            raise Conflict("This stock in was already recorded.")
    supplier = conn.execute("SELECT supplier_id, supplier_name FROM suppliers WHERE supplier_id = %s AND is_active",
                            (supplier_id,)).fetchone()
    if not supplier:
        raise ValidationError("Choose an active supplier.", {"supplier_id": "Choose an active supplier."})
    for pid in pids:
        row = conn.execute("SELECT is_active FROM products WHERE product_id = %s", (pid,)).fetchone()
        if not row or not row["is_active"]:
            raise ValidationError("Choose an active product for every item.")
    receipt_number = _new_receipt_number(conn)
    delivery = conn.execute(
        """INSERT INTO deliveries (delivery_reference, source, po_id, supplier_id, status, expected_date, received_date,
                                   received_at, received_by, inspected_by, inspection_notes, receipt_number,
                                   direct_reason, client_request_id, created_by)
           VALUES (%s, 'Direct stock in', NULL, %s, 'Received', %s, %s, NOW(), %s, %s, %s, %s, %s, %s, %s)
           RETURNING *""",
        (_new_delivery_reference(conn), supplier_id, received_date, received_date, user["user_id"], user["user_id"],
         notes, receipt_number, reason, request_id, user["user_id"]),
    ).fetchone()
    results = _record_lines(conn, user, delivery, lines, {}, receipt_number, receipt_number, "Direct stock in",
                            received_date)
    totals = _totals(results)
    audit(conn, user, "delivery.direct_stock_in", "delivery", delivery["delivery_reference"],
          {"receipt_number": receipt_number, "reason": reason, **totals}, ip)
    return {"po_number": None, "supplier_name": supplier["supplier_name"], "receipt_number": receipt_number,
            "delivery_reference": delivery["delivery_reference"], "is_direct": True, "lines": results, **totals}


def _totals(lines):
    return {
        "ordered_qty": sum(l["ordered_qty"] for l in lines),
        "accepted_qty": sum(l["accepted_qty"] for l in lines),
        "damaged_qty": sum(l["damaged_qty"] for l in lines),
        "missing_qty": sum(l["missing_qty"] for l in lines),
    }


# --------------------------------------------------------------------------- reads

PO_LIST_SQL = """
    SELECT po.po_id, po.po_number, po.status, po.order_date, po.expected_delivery_date, po.total_amount,
           po.notes, po.created_at, po.approved_at, po.sent_at, po.received_at, po.rejection_reason,
           s.supplier_id, s.supplier_name, s.contact_person, s.phone, s.email AS supplier_email,
           s.address AS supplier_address,
           cu.full_name AS created_by_name, cu.role AS created_by_role,
           au.full_name AS approved_by_name, su.full_name AS sent_by_name,
           au.role AS approved_by_role, su.role AS sent_by_role,
           po.rejected_at, ru.full_name AS rejected_by_name, ru.role AS rejected_by_role,
           du.full_name AS received_by_name, du.role AS received_by_role,
           (SELECT COUNT(*) FROM purchase_order_items i WHERE i.po_id = po.po_id) AS item_count,
           d.delivery_id, d.delivery_reference, d.status AS delivery_status, d.receipt_number, d.received_date
    FROM purchase_orders po
    JOIN suppliers s ON s.supplier_id = po.supplier_id
    JOIN users cu ON cu.user_id = po.created_by
    LEFT JOIN users au ON au.user_id = po.approved_by
    LEFT JOIN users su ON su.user_id = po.sent_by
    LEFT JOIN deliveries d ON d.po_id = po.po_id
    LEFT JOIN users ru ON ru.user_id = po.rejected_by
    LEFT JOIN users du ON du.user_id = d.received_by
"""


def list_purchase_orders(conn):
    return conn.execute(PO_LIST_SQL + " ORDER BY po.created_at DESC, po.po_id DESC").fetchall()


def get_purchase_order(conn, po_id=None, po_number=None):
    if po_id is not None:
        po = conn.execute(PO_LIST_SQL + " WHERE po.po_id = %s", (po_id,)).fetchone()
    else:
        po = conn.execute(PO_LIST_SQL + " WHERE po.po_number = %s", ((po_number or "").upper(),)).fetchone()
    if po is None:
        raise NotFound("That purchase order was not found.")
    po = dict(po)
    po["items"] = conn.execute(
        """SELECT i.po_item_id, i.product_id, p.sku, p.product_name, i.quantity_ordered, i.unit_cost, i.line_total,
                  p.quantity_in_stock
           FROM purchase_order_items i JOIN products p ON p.product_id = i.product_id
           WHERE i.po_id = %s ORDER BY i.po_item_id""",
        (po["po_id"],),
    ).fetchall()
    po["activity"] = conn.execute(
        """SELECT h.to_status, h.note, h.changed_at, u.full_name, u.role
           FROM po_status_history h JOIN users u ON u.user_id = h.changed_by
           WHERE h.po_id = %s ORDER BY h.changed_at, h.history_id""",
        (po["po_id"],),
    ).fetchall()
    # Older imports may have status fields and no matching history row.
    for status, timestamp, actor in (
        ("Pending Approval", "created_at", "created"),
        ("Approved", "approved_at", "approved"),
        ("Rejected", "rejected_at", "rejected"),
        ("Awaiting Delivery", "sent_at", "sent"),
        ("Received", "received_at", "received"),
    ):
        if po[timestamp] and not any(row["to_status"] == status for row in po["activity"]):
            po["activity"].append({"to_status": status, "changed_at": po[timestamp], "note": None,
                                   "full_name": po[f"{actor}_by_name"], "role": po[f"{actor}_by_role"]})
    po["activity"].sort(key=lambda row: row["changed_at"])
    if po["delivery_id"] and po["delivery_status"] == "Received":
        po["receipt"] = conn.execute(
            """SELECT COALESCE(SUM(accepted_qty),0)::int AS accepted_qty, COALESCE(SUM(damaged_qty),0)::int AS damaged_qty,
                      COALESCE(SUM(missing_qty),0)::int AS missing_qty
               FROM delivery_inspections WHERE delivery_id = %s""",
            (po["delivery_id"],),
        ).fetchone()
    else:
        po["receipt"] = None
    po["document_available"] = po["status"] in DOCUMENT_STATUSES
    return po


def purchase_order_document(conn, po_number):
    """Data for the official purchase order document (only after Owner approval)."""
    po = get_purchase_order(conn, po_number=po_number)
    if not po["document_available"]:
        raise Conflict(f"The purchase order document for {po['po_number']} is available after the owner approves it "
                       f"(current status: {po['status']}).")
    return po
