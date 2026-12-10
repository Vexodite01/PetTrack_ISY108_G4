"""Focused regression tests for PetTrack V5.1.1."""
import csv
from datetime import timedelta
from io import BytesIO, StringIO

from PIL import Image
from werkzeug.datastructures import FileStorage

from conftest import reconciled, stock
from services.common import today_manila
from test_defects import log
from test_procurement import make_po, receive_body


def data(response):
    assert response.status_code in (200, 201), response.get_data(as_text=True)
    return response.get_json()["data"]


def test_product_sorting_uses_filtered_catalog_before_pagination(owner, catalog, admin):
    products = [data(owner.post("/api/products", {
        "product_name": f"Sorting product {i:02}", "category": "Dog food", "quantity_in_stock": i,
        "minimum_stock": 12, "unit_price": "22.50", "unit_cost": "10.25",
    })) for i in range(1, 10)]
    url = "/api/products?q=Sorting"
    first = data(owner.get(url))["list"]
    assert first["total"] == 9 and first["rows"][0]["product_id"] == products[-1]["product_id"]
    assert [r["quantity_in_stock"] for r in data(owner.get(url + "&sort=stock_high&page=2"))["list"]["rows"]] == [2, 1]
    for sort in ("stock_low", "name", "oldest"):
        assert data(owner.get(url + "&sort=" + sort))["list"]["rows"][0]["product_id"] == products[0]["product_id"]
    assert data(owner.get(url + "&sort=unknown"))["list"]["rows"] == first["rows"]
    detail = data(owner.get(f"/api/products/{products[-1]['product_id']}"))
    assert detail["inventory_value"] == "92.25"
    assert reconciled(admin)


def test_supplier_email_is_optional_and_checked_on_create_and_edit(owner, staff):
    assert staff.post("/api/suppliers", {"supplier_name": "Forbidden"}).status_code == 403
    assert owner.post("/api/suppliers", {"supplier_name": "Invalid", "email": "name@bad"}).status_code == 422
    saved = data(owner.post("/api/suppliers", {"supplier_name": "Minimal supplier", "email": ""}))
    assert all(saved[field] is None for field in ("contact_person", "email", "phone", "address"))
    url = f"/api/suppliers/{saved['supplier_id']}"
    assert owner.patch(url, {"supplier_name": "Minimal supplier", "email": "x y@example.com"}).status_code == 422
    assert data(owner.patch(url, {"supplier_name": "Minimal supplier", "email": "orders@example.com"}))["email"] == "orders@example.com"


def test_order_activity_records_real_actors_and_dates(owner, staff, catalog):
    po = make_po(staff, catalog, items=(("DOG-001", 2),))
    endpoint = f"/api/orders/{po['po_id']}"
    assert staff.post(endpoint + "/approve").status_code == 403
    assert data(owner.post(endpoint + "/approve"))["status"] == "Approved"
    assert data(owner.post(endpoint + "/send"))["status"] == "Awaiting Delivery"
    data(staff.post(endpoint + "/receive", receive_body(po, catalog, [("DOG-001", 2, 0, 0)])))
    activity = data(owner.get(f"/api/orders/{po['po_number']}"))["activity"]
    assert [(a["to_status"], a["full_name"], a["role"]) for a in activity] == [
        ("Pending Approval", "Test Staff", "Staff"), ("Approved", "Test Owner", "Owner"),
        ("Awaiting Delivery", "Test Owner", "Owner"), ("Received", "Test Staff", "Staff"),
    ]
    assert all(a["changed_at"].endswith("+08:00") for a in activity)


def test_resolution_requires_choice_and_moves_inventory_once(owner, staff, catalog, admin):
    defect = log(staff, catalog)
    endpoint = f"/api/defects/{defect['defect_id']}"
    assert owner.post(endpoint + "/resolve", {"resolution_type": ""}).status_code == 422
    assert stock(admin, "DOG-001") == 18
    assert owner.post(endpoint + "/resolve", {"resolution_type": "Replacement"}).status_code == 200
    assert owner.post(endpoint + "/resolve", {"resolution_type": "Replacement"}).status_code == 409
    assert owner.post(endpoint + "/write-off").status_code == 409
    assert stock(admin, "DOG-001") == 20 and reconciled(admin)


def test_historical_exports_select_the_same_defect_rows_and_label_live_stock(owner, staff, catalog, admin):
    earlier = log(staff, catalog, qty=1)
    later = log(staff, catalog, qty=2)
    old = today_manila() - timedelta(days=90)
    admin.execute("UPDATE defect_logs SET incident_date = %s WHERE defect_id = %s", (old, earlier["defect_id"]))
    query = f"report=defects&range=custom&from={old}&to={old}"
    response = owner.get("/reports/export.csv?" + query)
    assert response.status_code == 200 and response.headers["X-Row-Count"] == "1"
    rows = list(csv.reader(StringIO(response.data.decode("utf-8-sig"))))
    assert rows[4][0] == "Incident ID" and rows[5][0] == earlier["issue_code"]
    assert "Existing Inventory" in rows[5] and "650.00" in rows[5]
    printing = owner.get("/reports/print?" + query)
    assert printing.status_code == 200
    html = printing.get_data(as_text=True)
    assert "Defects and discrepancies" in html and earlier["issue_code"] in html and later["issue_code"] not in html
    assert "sam_s_pet_corner_logo_trimmed.png" in html and "Current Inventory Snapshot" not in html
    all_time = owner.get("/reports/export.csv?report=defects&range=today&scope=all")
    assert all_time.headers["X-Row-Count"] == "2" and old.isoformat() in all_time.get_data(as_text=True)
    summary = owner.get(f"/reports/print?range=custom&from={old}&to={old}").get_data(as_text=True)
    assert "Activity During the Reporting Period" in summary and "Current Inventory Snapshot" in summary
    assert "Defects and discrepancies (1 units)" in summary and "₱11,250.00" in summary
    assert owner.get(f"/reports/export.csv?report=movements&range=custom&from={today_manila()}&to={old}").status_code == 422


def test_report_movement_scope_and_historical_unit_values(owner, catalog):
    filtered = owner.get("/reports/export.csv?report=movements&range=all&scope=view&q=DOG-001")
    assert filtered.headers["X-Row-Count"] == "1"
    rows = list(csv.reader(StringIO(filtered.data.decode("utf-8-sig"))))
    assert rows[-1][rows[-2].index("Recorded Unit Value")] == ""  # the opening balance has no saved price
    assert owner.get("/reports/export.csv?report=movements&range=all&scope=period&q=DOG-001").headers["X-Row-Count"] == "2"
    print_filtered = owner.get("/reports/print?report=movements&range=all&scope=view&q=DOG-001").get_data(as_text=True)
    assert "Test Dog Food" in print_filtered and "Test Cat Food" not in print_filtered


def _photo_file(size=(350, 300), fmt="PNG", filename="photo.png"):
    stream = BytesIO()
    Image.new("RGB", size, "orange").save(stream, fmt, exif=b"Exif\x00\x00" if fmt == "JPEG" else b"")
    stream.seek(0)
    return FileStorage(stream, filename=filename)


def test_profile_photo_validation_storage_and_permissions(owner, staff, anon, users, admin):
    owner_id, staff_id = users["owner"]["user_id"], users["staff"]["user_id"]
    photo_url = f"/account/photo/{staff_id}"
    assert staff.c.post("/account/profile", data={"action": "upload", "photo": _photo_file()}).status_code == 400
    for upload in ((BytesIO(b'<svg xmlns="http://www.w3.org/2000/svg"/>'), "fake.png"),
                   _photo_file(size=(2049, 1)), (BytesIO(b"A" * (768 * 1024 + 1)), "big.png")):
        response = staff.c.post("/account/profile", data={
            "csrf_token": staff._token(), "action": "upload", "photo": upload})
        assert response.status_code == 422
    for fmt in ("PNG", "JPEG", "WEBP"):
        response = staff.c.post("/account/profile", data={"csrf_token": staff._token(), "action": "upload",
                                                          "photo": _photo_file(fmt=fmt, filename="misleading.txt"),
                                                          "user_id": owner_id, "role": "Owner"})
        assert response.status_code == 303
        img = owner.get(photo_url)
        assert img.mimetype == "image/jpeg" and img.headers["Cache-Control"] == "no-store"
        with Image.open(BytesIO(img.data)) as photo:
            assert max(photo.size) == 256 and not photo.getexif()
    assert "Profile picture saved" in staff.get("/account/profile").get_data(as_text=True)
    anonymous = anon.get(photo_url)
    assert anonymous.status_code == 302 and "/login" in anonymous.headers["Location"]
    assert staff.get(f"/account/photo/{owner_id}").status_code == 403
    saved = admin.execute("SELECT role, profile_photo, password_hash FROM users WHERE user_id = %s", (owner_id,)).fetchone()
    assert saved == {"role": "Owner", "profile_photo": None, "password_hash": users["owner"]["password_hash"]}
    assert admin.execute("SELECT role FROM users WHERE user_id = %s", (staff_id,)).fetchone()["role"] == "Staff"
    remove = staff.c.post("/account/profile", data={"csrf_token": staff._token(), "action": "remove"})
    assert remove.status_code == 303 and owner.get(photo_url).status_code == 404


def test_delivery_lists_earliest_pending_and_latest_received_first(owner, staff, catalog, admin):
    today = today_manila()
    pending = [make_po(staff, catalog, items=(("DOG-001", 1),)) for _ in range(3)]
    offsets = (2, -1, -3)
    for po, offset in zip(pending, offsets):
        data(owner.post(f"/api/orders/{po['po_id']}/approve"))
        admin.execute(
            "UPDATE purchase_orders SET order_date = %s, expected_delivery_date = %s WHERE po_id = %s",
            (today - timedelta(days=6), today + timedelta(days=offset), po["po_id"]),
        )

    received = [make_po(staff, catalog, items=(("CAT-001", 1),)) for _ in range(2)]
    for po in received:
        prefix = f"/api/orders/{po['po_id']}"
        data(owner.post(prefix + "/approve"))
        data(owner.post(prefix + "/send"))
        data(staff.post(prefix + "/receive", receive_body(po, catalog, [("CAT-001", 1, 0, 0)])))

    deliveries = data(owner.get("/api/deliveries"))
    assert [po["po_number"] for po in deliveries["awaiting"]] == [po["po_number"] for po in pending[::-1]]
    assert [po["po_number"] for po in deliveries["received"]] == [po["po_number"] for po in received[::-1]]
