"""Defect / missing incidents: deducted once, resolutions with distinct stock effects."""
from services.common import today_manila

from conftest import reconciled, stock


def log(client, catalog, sku="DOG-001", qty=2, issue="Expired"):
    r = client.post("/api/defects", {"product_id": catalog["products"][sku]["product_id"], "quantity": qty,
                                     "issue_type": issue, "incident_date": today_manila().isoformat(),
                                     "issue_notes": "Found on shelf", "request_id": None})
    assert r.status_code in (200, 201), r.get_json()
    return r.get_json()["data"]


def test_inventory_defect_deducts_once(staff, catalog, admin):
    d = log(staff, catalog)
    assert stock(admin, "DOG-001") == 18
    assert d["stock_deducted"] is True and d["source"] == "Existing inventory"
    assert reconciled(admin)


def test_defect_cannot_exceed_stock(staff, catalog, admin):
    r = staff.post("/api/defects", {"product_id": catalog["products"]["CAT-001"]["product_id"], "quantity": 9,
                                    "issue_type": "Broken", "incident_date": today_manila().isoformat()})
    assert r.status_code in (409, 422)
    assert stock(admin, "CAT-001") == 5


def test_write_off_does_not_deduct_again(owner, staff, catalog, admin):
    d = log(staff, catalog)
    assert staff.post(f"/api/defects/{d['defect_id']}/write-off").status_code == 403
    assert owner.post(f"/api/defects/{d['defect_id']}/write-off", {"resolution_notes": "Disposed"}).status_code == 200
    assert stock(admin, "DOG-001") == 18
    assert owner.post(f"/api/defects/{d['defect_id']}/write-off").status_code == 409


def test_resolution_types_have_distinct_effects(owner, staff, catalog, admin):
    a, b, c = log(staff, catalog), log(staff, catalog), log(staff, catalog)       # stock 20 -> 14
    assert stock(admin, "DOG-001") == 14
    owner.post(f"/api/defects/{a['defect_id']}/resolve", {"resolution_type": "Replacement"})
    assert stock(admin, "DOG-001") == 16
    owner.post(f"/api/defects/{b['defect_id']}/resolve", {"resolution_type": "Returned to stock"})
    assert stock(admin, "DOG-001") == 18
    owner.post(f"/api/defects/{c['defect_id']}/resolve", {"resolution_type": "Credit"})
    assert stock(admin, "DOG-001") == 18
    assert reconciled(admin)


def test_delivery_issue_cannot_be_returned_to_stock(owner, catalog, admin):
    from test_procurement import make_po, receive_body
    po = make_po(owner, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    owner.post(f"/api/orders/{po['po_id']}/send")            # V5.1: must be marked as sent first
    owner.post(f"/api/orders/{po['po_id']}/receive", receive_body(po, catalog, [("DOG-001", 9, 1, 0), ("CAT-001", 24, 0, 0)]))
    defect_id = admin.execute("SELECT defect_id FROM defect_logs").fetchone()["defect_id"]
    r = owner.post(f"/api/defects/{defect_id}/resolve", {"resolution_type": "Returned to stock"})
    assert r.status_code == 422
    assert owner.post(f"/api/defects/{defect_id}/resolve", {"resolution_type": "Replacement"}).status_code == 200
    assert stock(admin, "DOG-001") == 20 + 9 + 1 and reconciled(admin)


def test_followups_recorded(staff, catalog, admin):
    d = log(staff, catalog)
    assert staff.post(f"/api/defects/{d['defect_id']}/followups", {"action": "Called supplier"}).status_code == 200
    assert admin.execute("SELECT COUNT(*) AS n FROM defect_followups WHERE defect_id = %s",
                         (d["defect_id"],)).fetchone()["n"] >= 1


def test_defect_csv_export_is_injection_safe(staff, catalog):
    staff.post("/api/defects", {"product_id": catalog["products"]["DOG-001"]["product_id"], "quantity": 1,
                                "issue_type": "Broken", "incident_date": today_manila().isoformat(),
                                "issue_notes": "=HYPERLINK(\"http://x.example\")"})
    text = staff.get("/defects/export.csv").get_data(as_text=True)
    assert "'=HYPERLINK" in text
