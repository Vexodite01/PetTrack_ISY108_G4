"""Purchase-order lifecycle and delivery receiving."""
from datetime import timedelta

from services.common import today_manila

from conftest import reconciled, stock


def make_po(client, catalog, items=(("DOG-001", 10), ("CAT-001", 24))):
    body = {"supplier_id": catalog["supplier"]["supplier_id"],
            "expected_delivery_date": (today_manila() + timedelta(days=3)).isoformat(),
            "items": [{"product_id": catalog["products"][sku]["product_id"], "quantity": q,
                       "unit_cost": "0.01"} for sku, q in items]}          # browser-sent cost must be ignored
    r = client.post("/api/orders", body)
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()["data"]


def receive_body(po, catalog, lines, confirmed=True):
    return {"received_date": today_manila().isoformat(), "inspection_confirmed": confirmed,
            "lines": [{"product_id": catalog["products"][sku]["product_id"], "accepted_qty": a, "damaged_qty": d,
                       "missing_qty": m} for sku, a, d, m in lines]}


def test_staff_creates_po_with_server_side_costs(staff, catalog):
    po = make_po(staff, catalog)
    assert po["status"] == "Pending Approval"
    assert po["total_amount"] in ("7460.00", 7460)             # 10 x 650 + 24 x 40


def test_staff_cannot_approve_but_owner_can(staff, owner, catalog, admin):
    po = make_po(staff, catalog)
    assert staff.post(f"/api/orders/{po['po_id']}/approve").status_code == 403
    assert owner.post(f"/api/orders/{po['po_id']}/approve").status_code == 200
    row = admin.execute("SELECT status, approved_by FROM purchase_orders").fetchone()
    assert row["status"] == "Approved" and row["approved_by"] is not None
    hist = [h["to_status"] for h in admin.execute("SELECT to_status FROM po_status_history ORDER BY history_id")]
    assert hist == ["Pending Approval", "Approved"]


def test_reject_and_invalid_transitions(owner, catalog):
    po = make_po(owner, catalog)
    assert owner.post(f"/api/orders/{po['po_id']}/send").status_code == 409        # not approved yet
    assert owner.post(f"/api/orders/{po['po_id']}/reject", {"reason": "Supplier out of stock"}).status_code == 200
    assert owner.post(f"/api/orders/{po['po_id']}/approve").status_code == 409


def test_cannot_receive_unapproved_po(owner, catalog):
    po = make_po(owner, catalog)
    r = owner.post(f"/api/orders/{po['po_id']}/receive",
                   receive_body(po, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)]))
    assert r.status_code == 409


def test_receiving_stocks_only_accepted_units(owner, staff, catalog, admin):
    po = make_po(owner, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    assert owner.post(f"/api/orders/{po['po_id']}/send").status_code == 200
    bad = owner.post(f"/api/orders/{po['po_id']}/receive",
                     receive_body(po, catalog, [("DOG-001", 9, 0, 0), ("CAT-001", 24, 0, 0)]))
    assert bad.status_code == 422                                          # 9 + 0 + 0 != 10
    unconfirmed = owner.post(f"/api/orders/{po['po_id']}/receive",
                             receive_body(po, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)], confirmed=False))
    assert unconfirmed.status_code == 422
    r = staff.post(f"/api/orders/{po['po_id']}/receive",
                   receive_body(po, catalog, [("DOG-001", 8, 1, 1), ("CAT-001", 24, 0, 0)]))
    assert r.status_code in (200, 201), r.get_json()
    data = r.get_json()["data"]
    assert data["receipt_number"].startswith("RCV-")
    assert stock(admin, "DOG-001") == 20 + 8 and stock(admin, "CAT-001") == 5 + 24
    defects = admin.execute("SELECT issue_type, quantity, stock_deducted, source FROM defect_logs ORDER BY issue_type").fetchall()
    assert [(d["issue_type"], d["quantity"], d["stock_deducted"], d["source"]) for d in defects] == [
        ("Damaged in Delivery", 1, False, "Delivery inspection"), ("Missing", 1, False, "Delivery inspection")]
    assert admin.execute("SELECT status FROM purchase_orders").fetchone()["status"] == "Received"
    assert reconciled(admin)
    again = owner.post(f"/api/orders/{po['po_id']}/receive",
                       receive_body(po, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)]))
    assert again.status_code == 409                                        # duplicate receipt prevented
    assert stock(admin, "DOG-001") == 28


def test_every_po_line_must_be_inspected(owner, catalog):
    po = make_po(owner, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    owner.post(f"/api/orders/{po['po_id']}/send")
    r = owner.post(f"/api/orders/{po['po_id']}/receive", receive_body(po, catalog, [("DOG-001", 10, 0, 0)]))
    assert r.status_code == 422


def test_direct_stock_in_requires_reason_and_owner(owner, staff, catalog, admin):
    body = {"supplier_id": catalog["supplier"]["supplier_id"], "received_date": today_manila().isoformat(),
            "inspection_confirmed": True,
            "lines": [{"product_id": catalog["products"]["BRD-001"]["product_id"], "ordered_qty": 6,
                       "accepted_qty": 6, "damaged_qty": 0, "missing_qty": 0}]}
    assert staff.post("/api/deliveries/direct", dict(body, direct_reason="Walk-in supplier")).status_code == 403
    assert owner.post("/api/deliveries/direct", body).status_code == 422
    r = owner.post("/api/deliveries/direct", dict(body, direct_reason="Supplier delivered without a PO"))
    assert r.status_code in (200, 201), r.get_json()
    assert stock(admin, "BRD-001") == 6 and reconciled(admin)
