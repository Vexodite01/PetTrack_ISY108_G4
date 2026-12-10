"""Concurrency: row locks keep stock correct when two requests arrive at the same moment."""
import threading

from services.common import today_manila

from conftest import OWNER_EMAIL, OWNER_PW, STAFF_EMAIL, STAFF_PW, ApiClient, reconciled, stock


def run_parallel(funcs):
    results, barrier = [None] * len(funcs), threading.Barrier(len(funcs))

    def wrap(i, fn):
        barrier.wait()
        results[i] = fn()
    threads = [threading.Thread(target=wrap, args=(i, f)) for i, f in enumerate(funcs)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    return results


def client(app, email, pw):
    c = ApiClient(app.test_client())
    assert c.login(email, pw).status_code == 302
    return c


def test_two_sales_cannot_oversell(app, users, catalog, admin):
    pid = catalog["products"]["CAT-001"]["product_id"]               # 5 in stock
    a, b = client(app, STAFF_EMAIL, STAFF_PW), client(app, OWNER_EMAIL, OWNER_PW)
    body = {"product_id": pid, "quantity": 4, "unit_price": "65"}
    codes = sorted(r.status_code for r in run_parallel([lambda: a.post("/api/sales", body),
                                                        lambda: b.post("/api/sales", body)]))
    assert codes == [200, 409] or codes == [201, 409]
    assert stock(admin, "CAT-001") == 1 and reconciled(admin)


def test_many_small_sales_stay_consistent(app, users, catalog, admin):
    pid = catalog["products"]["DOG-001"]["product_id"]               # 20 in stock
    clients = [client(app, STAFF_EMAIL, STAFF_PW) for _ in range(6)]
    body = {"product_id": pid, "quantity": 3, "unit_price": "850"}
    results = run_parallel([lambda c=c: c.post("/api/sales", body) for c in clients])
    ok = sum(r.status_code in (200, 201) for r in results)
    assert ok == 6 and stock(admin, "DOG-001") == 2 and reconciled(admin)


def test_concurrent_receipt_confirmed_once(app, users, catalog, admin):
    from test_procurement import make_po, receive_body
    owner = client(app, OWNER_EMAIL, OWNER_PW)
    po = make_po(owner, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    owner.post(f"/api/orders/{po['po_id']}/send")            # V5.1: must be marked as sent first
    body = receive_body(po, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)])
    a, b = client(app, STAFF_EMAIL, STAFF_PW), client(app, OWNER_EMAIL, OWNER_PW)
    codes = sorted(r.status_code for r in run_parallel([
        lambda: a.post(f"/api/orders/{po['po_id']}/receive", body),
        lambda: b.post(f"/api/orders/{po['po_id']}/receive", body)]))
    assert codes in ([200, 409], [201, 409])
    assert stock(admin, "DOG-001") == 30 and stock(admin, "CAT-001") == 29
    assert admin.execute("SELECT COUNT(*) AS n FROM deliveries WHERE status = 'Received'").fetchone()["n"] == 1
    assert reconciled(admin)


def test_sale_and_defect_race(app, users, catalog, admin):
    pid = catalog["products"]["CAT-001"]["product_id"]               # 5 in stock
    a, b = client(app, STAFF_EMAIL, STAFF_PW), client(app, OWNER_EMAIL, OWNER_PW)
    results = run_parallel([
        lambda: a.post("/api/sales", {"product_id": pid, "quantity": 4, "unit_price": "65"}),
        lambda: b.post("/api/defects", {"product_id": pid, "quantity": 3, "issue_type": "Broken",
                                        "incident_date": today_manila().isoformat()})])
    assert sum(r.status_code in (200, 201) for r in results) == 1
    assert stock(admin, "CAT-001") >= 0 and reconciled(admin)
