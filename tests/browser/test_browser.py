"""
End-to-end browser tests (Playwright + Chromium) against a live Flask server and the PostgreSQL test DB.

    python -m pip install playwright==1.63.0
    python -m playwright install chromium
    python -m pytest tests/browser -v

Tests marked `htmx` need static/vendor/htmx.min.js (python scripts/fetch_vendor.py); without it
they are SKIPPED and the remaining tests check the full-page fallback navigation instead.
"""
import os
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed")
from werkzeug.serving import make_server  # noqa: E402

from conftest import OWNER_PW, OWNER_USERNAME, STAFF_PW, STAFF_USERNAME  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
HAS_HTMX = (ROOT / "static" / "vendor" / "htmx.min.js").exists()
needs_htmx = pytest.mark.skipif(not HAS_HTMX, reason="static/vendor/htmx.min.js missing (run scripts/fetch_vendor.py)")
PAGES = [("overview", "/overview"), ("products", "/products"), ("orders", "/orders"),
         ("inspection", "/inspection"), ("defects", "/defects"), ("reports", "/reports")]
pytestmark = pytest.mark.browser


@pytest.fixture()
def server(app, catalog):
    srv = make_server("127.0.0.1", 0, app, threaded=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"))
        yield b
        b.close()


class Watched:
    """A page that records console errors, uncaught exceptions and failed asset requests."""

    def __init__(self, browser, base):
        self.base = base
        self.ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        self.page = self.ctx.new_page()
        self.problems = []
        self.page.on("pageerror", lambda e: self.problems.append(f"pageerror: {e}"))
        self.page.on("console", lambda m: self.problems.append(f"console: {m.text}") if m.type == "error" else None)
        self.page.on("response", lambda r: self.problems.append(f"{r.status} {r.url}")
                     if r.status >= 400 and "/static/" in r.url else None)

    def login(self, username, password):
        self.page.goto(self.base + "/login")
        self.page.fill("input[name=username]", username)
        self.page.fill("input[name=password]", password)
        self.page.click("form button[type=submit]")
        self.page.wait_for_url("**/overview")
        return self

    def goto(self, path):
        self.page.goto(self.base + path)
        self.page.wait_for_load_state("networkidle")

    def visible(self, selector, timeout=4000):
        """Wait (briefly) for an element to be shown; some modals load their options first."""
        try:
            self.page.locator(selector).first.wait_for(state="visible", timeout=timeout)
            return True
        except pw.TimeoutError:
            return False

    def hidden(self, selector, timeout=4000):
        try:
            self.page.locator(selector).first.wait_for(state="hidden", timeout=timeout)
            return True
        except pw.TimeoutError:
            return False


@pytest.fixture()
def owner_page(browser, server):
    w = Watched(browser, server).login(OWNER_USERNAME, OWNER_PW)
    yield w
    w.ctx.close()


@pytest.fixture()
def staff_page(browser, server):
    w = Watched(browser, server).login(STAFF_USERNAME, STAFF_PW)
    yield w
    w.ctx.close()


def test_login_form_starts_empty(browser, server):
    w = Watched(browser, server)
    w.goto("/login")
    assert w.page.input_value("input[name=username]") == ""
    assert w.page.get_attribute("input[name=username]", "placeholder") == "Enter your username"
    assert w.page.input_value("input[name=password]") == ""
    assert "jeolee" not in w.page.content().lower()
    assert w.problems == []


def test_every_page_loads_without_errors(owner_page):
    for key, path in PAGES:
        owner_page.goto(path)
        assert owner_page.page.locator(f'#sidebar [data-nav="{key}"][aria-current="page"]').count() == 1, key
        assert owner_page.page.locator("iframe").count() == 0
    assert owner_page.problems == []


def test_staff_sees_no_reports_link_and_gets_403(staff_page):
    assert staff_page.page.locator('#sidebar [data-nav="reports"]').count() == 0
    resp = staff_page.page.goto(staff_page.base + "/reports")
    assert resp.status == 403


def test_global_search_ctrl_k_finds_database_product(owner_page):
    owner_page.goto("/orders")
    owner_page.page.keyboard.press("Control+k")
    assert owner_page.page.evaluate("document.activeElement.id") == "globalSearch"
    owner_page.page.keyboard.type("Bird Seed")
    owner_page.page.wait_for_selector("#pettrack-global-search-dropdown >> text=Test Bird Seed 1kg")
    owner_page.page.keyboard.press("Escape")
    assert owner_page.hidden("#pettrack-global-search-dropdown >> text=Test Bird Seed 1kg")


def test_stock_out_modal_records_real_sale(owner_page, admin):
    p = owner_page.page
    owner_page.goto("/products")
    p.click("#btn-stockout")
    assert owner_page.visible("#modal-stockout")
    assert "Automatically generated" in p.inner_text("#modal-stockout")          # no manual sale reference
    p.fill("#so-product-search", "dog-001")
    p.wait_for_selector(".pt-combo-pop:not([hidden]) [role=option]")
    p.keyboard.press("Enter")                                                     # keyboard selection
    assert p.input_value("#so-product") == str(admin.execute(
        "SELECT product_id FROM products WHERE sku = 'DOG-001'").fetchone()["product_id"])
    p.fill("#so-quantity", "2")
    p.click("#so-submit")
    p.wait_for_selector("#modal-sale:not(.hidden)")              # receipt only after the commit
    assert p.inner_text("#sale-ref") == "SALE-0001"
    assert admin.execute("SELECT quantity_in_stock FROM products WHERE sku = 'DOG-001'").fetchone()["quantity_in_stock"] == 18
    assert admin.execute("SELECT COUNT(*) AS n FROM sales").fetchone()["n"] == 1
    assert owner_page.problems == []


def test_stock_out_combobox_mouse_keyboard_and_stale_selection(owner_page):
    p = owner_page.page
    owner_page.goto("/products")
    p.click("#btn-stockout")
    p.click("#so-product-picker .pt-combo-toggle")                              # chevron shows every product
    pop = ".pt-combo-pop:not([hidden])"
    p.wait_for_selector(pop)
    assert p.locator(f"{pop} [role=option]").count() == 3
    out = p.locator(f'{pop} [role=option]', has_text="BRD-001")
    assert out.get_attribute("aria-disabled") == "true" and "Out of stock" in out.inner_text()
    out.click(force=True)                                                         # disabled: nothing selected
    assert p.input_value("#so-product") == ""
    p.locator(f'{pop} [role=option]', has_text="CAT-001").click()                # mouse selection
    assert p.input_value("#so-product") != "" and "Test Cat Food Can" in p.input_value("#so-product-search")
    assert p.input_value("#so-unit-price") == "65.00"
    p.fill("#so-product-search", "Test Cat")                                     # edited text clears the selection
    assert p.input_value("#so-product") == ""
    assert p.locator("#so-submit").is_disabled()
    p.keyboard.press("ArrowDown"); p.keyboard.press("Enter")
    assert p.input_value("#so-product") != ""
    p.fill("#so-product-search", "zzz-no-match")
    assert owner_page.visible(f"{pop} .pt-combo-empty")
    p.keyboard.press("Escape")                                                    # closes the list, not the modal
    assert owner_page.hidden(pop) and owner_page.visible("#modal-stockout")
    p.mouse.click(5, 5)                                                           # click outside closes lists
    assert owner_page.problems == []


def test_modals_open_and_close(owner_page):
    checks = [("/products", "#btn-add", "#modal-add"), ("/orders", "#createPoBtn", "#modalCreate"),
              ("/defects", "[data-open-log]", "#logModal"), ("/reports", "#exportBtn", "#exportModal")]
    for path, trigger, modal in checks:
        owner_page.goto(path)
        assert owner_page.page.locator(trigger).count() > 0, trigger
        owner_page.page.locator(trigger).first.click()
        assert owner_page.visible(modal), modal
        owner_page.page.keyboard.press("Escape")
        assert owner_page.hidden(modal), modal
    assert owner_page.problems == []


def test_reports_charts_render_from_database(owner_page):
    owner_page.goto("/reports")
    assert owner_page.page.locator("#moveChart svg rect").count() > 0
    assert owner_page.page.locator("#lowChart svg circle").count() > 0


def test_refresh_keeps_session_and_query_params(owner_page):
    owner_page.goto("/products?q=cat")
    owner_page.page.reload()
    owner_page.page.wait_for_load_state("networkidle")
    assert owner_page.page.url.endswith("/products?q=cat")
    assert owner_page.page.input_value("#product-search") == "cat"


# ---------------------------------------------------------------- HTMX-only behaviour

@needs_htmx
def test_htmx_navigation_keeps_shell_mounted(owner_page):
    p = owner_page.page
    p.evaluate("document.getElementById('sidebar').dataset.marker = 'kept'")
    for key, path in PAGES[1:] + PAGES[:1]:
        p.click(f'#sidebar [data-nav="{key}"]')
        p.wait_for_url("**" + path)
        p.wait_for_load_state("networkidle")
        assert p.evaluate("document.getElementById('sidebar').dataset.marker") == "kept", key
        assert p.locator(f'#sidebar [data-nav="{key}"][aria-current="page"]').count() == 1
    assert owner_page.problems == []


def wait_page(p, key):
    p.wait_for_function("k => { const el = document.querySelector('#page-root [data-page]'); return el && el.dataset.page === k; }",
                        arg=key)
    p.wait_for_load_state("networkidle")


@needs_htmx
def test_htmx_back_forward_and_no_duplicate_listeners(owner_page):
    p = owner_page.page
    for _ in range(4):
        for key, _path in PAGES:
            p.click(f'#sidebar [data-nav="{key}"]')
            wait_page(p, key)                      # V5.1: wait for the swap itself (the old wait was racy)
    p.go_back(); p.wait_for_load_state("networkidle")
    assert p.url.endswith("/reports") or p.url.endswith("/defects")
    p.go_forward(); p.wait_for_load_state("networkidle")
    p.click('#sidebar [data-nav="reports"]'); p.wait_for_load_state("networkidle")
    # one click must open the modal exactly once (duplicated listeners would toggle it closed again)
    p.click("#exportBtn")
    assert owner_page.visible("#exportModal")
    assert owner_page.problems == []


@needs_htmx
def test_htmx_session_expiry_redirects_to_login(owner_page):
    p = owner_page.page
    owner_page.ctx.clear_cookies()
    p.click('#sidebar [data-nav="products"]')
    p.wait_for_url("**/login**")
    assert p.locator("#sidebar").count() == 0          # the login page replaced the document, not <main>


# ---------------------------------------------------------------- V5.1 end-to-end checks

@needs_htmx
def test_comboboxes_and_modals_survive_repeated_navigation(owner_page):
    p = owner_page.page
    for _ in range(3):
        for key, _path in PAGES:
            p.click(f'#sidebar [data-nav="{key}"]')
            wait_page(p, key)
    p.click('#sidebar [data-nav="products"]'); wait_page(p, "products")
    # only the current page's pickers exist (old ones were removed with their pages)
    assert p.evaluate("document.querySelectorAll('.pt-combo-pop').length") == 1
    p.click("#btn-stockout")
    p.click("#so-product-picker .pt-combo-toggle")
    assert p.locator(".pt-combo-pop:not([hidden]) [role=option]").count() == 3   # one list, not duplicates
    p.keyboard.press("Escape"); p.keyboard.press("Escape")
    assert owner_page.hidden("#modal-stockout")
    p.click('#sidebar [data-nav="orders"]'); wait_page(p, "orders")
    assert p.evaluate("document.querySelectorAll('.pt-combo-pop').length") == 1   # supplier picker only
    p.click("#createPoBtn")
    assert owner_page.visible("#modalCreate")
    assert p.evaluate("document.querySelectorAll('.pt-combo-pop').length") == 2   # supplier + first line
    assert owner_page.problems == []


def test_create_po_with_quick_supplier_and_searchable_products(owner_page, admin):
    p = owner_page.page
    owner_page.goto("/orders")
    p.click("#createPoBtn")
    assert owner_page.visible("#modalCreate")
    p.wait_for_function("() => document.activeElement && document.activeElement.id === 'createSupplierSearch'")  # autofocus done
    first_row = "#createRows [data-idx='0']"
    p.fill(f"{first_row} .pt-combo-input", "bird")
    p.wait_for_selector(".pt-combo-pop:not([hidden]) [role=option]")
    p.keyboard.press("Enter")
    p.fill(f"{first_row} input[name=quantity]", "6")
    # Quick Add suspends the order form and preserves the draft.
    p.click("#quickSupplierBtn")
    assert owner_page.visible("#modalQuickSupplier") and owner_page.hidden("#modalCreate")
    p.fill("#quickSupplierForm input[name=supplier_name]", "Shortcut Pet Wholesale")
    p.click("#qsSubmit")
    assert owner_page.hidden("#modalQuickSupplier") and owner_page.visible("#modalCreate")
    assert p.input_value("#createSupplierSearch") == "Shortcut Pet Wholesale"
    assert p.input_value(f"{first_row} input[name=quantity]") == "6"           # order lines kept
    assert "Test Bird Seed 1kg" in p.input_value(f"{first_row} .pt-combo-input")
    # a product already on the order cannot be added twice
    p.click("#addItemBtn")
    p.fill("#createRows [data-idx='1'] .pt-combo-input", "BRD")
    dup = p.locator(".pt-combo-pop:not([hidden]) [role=option]", has_text="BRD-001")
    assert dup.get_attribute("aria-disabled") == "true" and "Already on this order" in dup.inner_text()
    p.keyboard.press("Escape")
    p.click("#createRows [data-idx='1'] [data-remove]")
    from services.common import today_manila
    assert p.input_value("#createExpected") == ""
    p.click("#createSubmit")
    assert "Set an expected delivery date" in p.inner_text("#createError")
    p.fill("#createExpected", today_manila().isoformat())
    p.click("#createSubmit")
    assert owner_page.visible("#modalSubmitted")
    po = admin.execute("""SELECT s.supplier_name, i.quantity_ordered FROM purchase_orders po
                          JOIN suppliers s ON s.supplier_id = po.supplier_id
                          JOIN purchase_order_items i ON i.po_id = po.po_id""").fetchall()
    assert po == [{"supplier_name": "Shortcut Pet Wholesale", "quantity_ordered": 6}]
    assert owner_page.problems == []


def test_po_document_and_mark_as_sent_confirmation(owner_page, admin, catalog):
    from services.common import today_manila
    p = owner_page.page
    owner_id = admin.execute("SELECT user_id FROM users WHERE role = 'Owner'").fetchone()["user_id"]
    po = admin.execute("""INSERT INTO purchase_orders (supplier_id, status, expected_delivery_date, created_by, approved_by,
                                                       approved_at, total_amount)
                          VALUES (%s, 'Approved', %s, %s, %s, NOW(), 6500) RETURNING po_id, po_number""",
                       (catalog["supplier"]["supplier_id"], today_manila(), owner_id, owner_id)).fetchone()
    admin.execute("INSERT INTO purchase_order_items (po_id, product_id, quantity_ordered, unit_cost) VALUES (%s, %s, 10, 650)",
                  (po["po_id"], catalog["products"]["DOG-001"]["product_id"]))
    owner_page.goto(f"/orders?po={po['po_number']}")
    assert owner_page.visible("#dtDocument")
    with owner_page.ctx.expect_page() as new_tab:
        p.click("#dtDocView")
    doc = new_tab.value
    doc.wait_for_load_state()
    text = doc.inner_text("body")
    assert po["po_number"] in text and "Test Supplier Trading" in text and "₱6,500.00" in text
    doc.close()
    assert admin.execute("SELECT status FROM purchase_orders").fetchone()["status"] == "Approved"   # not sent by viewing
    p.click("#dtSend")
    assert owner_page.visible("#modalSendConfirm")
    assert "Confirm that this purchase order has been sent to the supplier." in p.inner_text("#modalSendConfirm")
    p.click("#scConfirm")
    assert owner_page.hidden("#modalSendConfirm")
    row = admin.execute("SELECT status, sent_by FROM purchase_orders").fetchone()
    assert row == {"status": "Awaiting Delivery", "sent_by": owner_id}
    assert owner_page.problems == []


def test_receive_view_shows_current_and_projected_stock(owner_page, admin, catalog):
    from services.common import today_manila
    p = owner_page.page
    owner_id = admin.execute("SELECT user_id FROM users WHERE role = 'Owner'").fetchone()["user_id"]
    po = admin.execute("""INSERT INTO purchase_orders (supplier_id, status, expected_delivery_date, created_by, approved_by,
                                                       approved_at, sent_by, sent_at)
                          VALUES (%s, 'Awaiting Delivery', %s, %s, %s, NOW(), %s, NOW()) RETURNING po_id, po_number""",
                       (catalog["supplier"]["supplier_id"], today_manila(), owner_id, owner_id, owner_id)).fetchone()
    admin.execute("INSERT INTO purchase_order_items (po_id, product_id, quantity_ordered, unit_cost) VALUES (%s, %s, 20, 650)",
                  (po["po_id"], catalog["products"]["DOG-001"]["product_id"]))
    owner_page.goto(f"/inspection?po={po['po_number']}")
    row = "#lineRows [data-line='0']"
    p.wait_for_selector(row)
    assert p.inner_text(f"{row} [data-cell=current]") == "20 units"
    assert p.inner_text(f"{row} [data-cell=after]").startswith("40 units")
    p.fill(f"{row} [data-field=damaged_qty]", "1")
    p.fill(f"{row} [data-field=missing_qty]", "1")
    assert p.inner_text(f"{row} [data-cell=after]").startswith("38 units")    # damaged / missing never stocked
    p.check("#rvChecked", force=True)
    p.click("#confirmBtn")
    p.wait_for_selector("#stockInModal:not(.hidden)")
    assert admin.execute("SELECT quantity_in_stock FROM products WHERE sku = 'DOG-001'").fetchone()["quantity_in_stock"] == 38
    assert owner_page.problems == []


def test_defect_other_type_filters_and_export_purpose(owner_page, admin):
    p = owner_page.page
    owner_page.goto("/defects")
    p.click("[data-open-log]")
    p.fill("#productSearch", "DOG-001")
    p.keyboard.press("ArrowDown"); p.keyboard.press("Enter")
    p.select_option("#issue_type", "Other")
    assert owner_page.visible("#otherBox")
    p.click("#logSubmit")
    assert "Specify issue" in p.inner_text("#logError")                         # required for Other
    p.fill("#issue_other", "Label printed wrong")
    p.click("#logSubmit")
    assert owner_page.visible("#savedModal")
    p.keyboard.press("Escape")
    row = admin.execute("SELECT issue_type, issue_other FROM defect_logs").fetchone()
    assert row == {"issue_type": "Other", "issue_other": "Label printed wrong"}
    # separate filters combine
    p.click('#statusTabs [data-status="Open"]')
    p.select_option("#filterType", "Other")
    assert p.locator("#defectRows [data-row]").count() == 1
    p.select_option("#filterSource", "Delivery inspection")
    assert p.locator("#defectRows [data-row]").count() == 0
    p.select_option("#filterSource", "all")
    assert "status=Open" in p.url and "type=Other" in p.url
    # export with an optional purpose
    p.click("#exportBtn")
    p.fill(".pt-export-pop input", "Insurance claim")
    with p.expect_download() as dl:
        p.click("[data-export-go]")
    assert dl.value.suggested_filename.startswith("defect_logs_")
    audit = admin.execute("SELECT details FROM audit_log WHERE action = 'defects.export'").fetchone()["details"]
    assert audit["purpose"] == "Insurance claim" and audit["rows"] == 1
    assert owner_page.problems == []


def test_date_fields_open_picker_on_click(owner_page):
    p = owner_page.page
    owner_page.goto("/defects")
    p.evaluate("""() => { window.__pickerOpened = 0;
        HTMLInputElement.prototype.showPicker = function () { window.__pickerOpened += 1; }; }""")
    p.click("[data-open-log]")
    p.click("#logged_at", position={"x": 20, "y": 20})                           # the text part, not the icon
    assert p.evaluate("window.__pickerOpened") == 1
    p.click("#logged_by")                                                          # readonly text field: nothing
    assert p.evaluate("window.__pickerOpened") == 1
    p.keyboard.press("Escape")
    assert owner_page.problems == []


def test_product_added_is_first_and_highlighted(owner_page):
    p = owner_page.page
    owner_page.goto("/products?sort=oldest&q=bird")
    p.click("#btn-add")
    p.fill("#ap-name", "Fresh Browser Product")
    p.select_option("#ap-category", "Dog food")
    p.fill("#add-form [name=unit_price]", "140")
    p.fill("#add-form [name=unit_cost]", "100")
    p.fill("#ap-qty", "2")
    p.click("#ap-submit")
    assert owner_page.visible("#modal-added")
    p.click("#added-view")
    first = p.locator("#product-rows [data-product-id]").first
    assert "Fresh Browser Product" in first.inner_text()
    assert "bg-brand-soft" in first.get_attribute("class")
    first.get_by_role("button", name="View").click()
    assert owner_page.visible("#drawer-product")
    assert "₱200.00" in p.inner_text("#drawer-body")
    assert owner_page.problems == []


def test_supplier_manager_highlights_new_record(owner_page):
    p = owner_page.page
    owner_page.goto("/orders")
    p.click("#suppliersBtn")
    p.fill("#supplierForm [name=supplier_name]", "Added in supplier manager")
    p.fill("#supplierForm [name=email]", "bad address")
    p.click("#supSubmit")
    assert p.locator("#supplierForm [name=email]").evaluate("(el) => !el.validity.valid")
    p.fill("#supplierForm [name=email]", "")
    p.click("#supSubmit")
    pw.expect(p.locator("#supSaved")).to_contain_text("Added in supplier manager added")
    assert "bg-brand-soft" in p.locator("#supplierList [data-supplier]", has_text="Added in supplier manager").get_attribute("class")
    p.get_by_role("button", name="Done", exact=True).click()
    assert owner_page.hidden("#modalSuppliers")
    assert owner_page.problems == []


def test_approval_confirmation_returns_to_order_without_dispatch(owner_page, staff, catalog, admin):
    from test_procurement import make_po

    po = make_po(staff, catalog)
    p = owner_page.page
    owner_page.goto(f"/orders?po={po['po_number']}")
    p.click("#rvApprove")
    assert owner_page.visible("#modalApproved")
    p.get_by_role("button", name="Continue to Order").click()
    assert owner_page.visible("#drawerDetail") and owner_page.hidden("#modalApproved")
    assert owner_page.visible("#dtDocView") and owner_page.visible("#dtDocPrint") and owner_page.visible("#dtSend")
    assert "Test Staff (Staff)" in p.inner_text("#dtActivity") and "Test Owner (Owner)" in p.inner_text("#dtActivity")
    assert admin.execute("SELECT status FROM purchase_orders").fetchone()["status"] == "Approved"
    assert owner_page.problems == []


def test_incident_write_off_dialog_does_not_reuse_notes(owner_page, staff, catalog, admin):
    from test_defects import log

    first, second = log(staff, catalog, qty=1), log(staff, catalog, qty=2)
    p = owner_page.page
    owner_page.goto("/defects")
    p.click(f"[data-action=resolve][data-id='{first['defect_id']}']")
    assert p.input_value("#resolution_type") == ""
    p.click("#detailResolve")
    assert "Choose a resolution method" in p.inner_text("#detailError")
    p.click("#detailWriteOff")
    assert owner_page.visible("#writeOffDialog")
    assert "₱650.00" in p.inner_text("#writeOffFacts")
    p.fill("#writeOffNotes", "Cancelled note")
    p.click("#writeOffCancel")
    p.keyboard.press("Escape")
    p.click(f"[data-action=writeoff][data-id='{second['defect_id']}']")
    assert owner_page.visible("#writeOffDialog")
    assert p.input_value("#writeOffNotes") == "" and "₱1,300.00" in p.inner_text("#writeOffFacts")
    p.fill("#writeOffNotes", "Confirmed loss")
    p.click("#writeOffConfirm")
    p.click(f"[data-action=view][data-id='{second['defect_id']}']")
    pw.expect(p.locator("#detailResolutionText")).to_contain_text("Confirmed loss")
    assert admin.execute("SELECT quantity_in_stock FROM products WHERE sku = 'DOG-001'").fetchone()["quantity_in_stock"] == 17
    assert owner_page.problems == []


@needs_htmx
def test_profile_staff_filters_and_export_control_after_navigation(owner_page, staff, catalog):
    from test_defects import log

    defect = log(staff, catalog)
    p = owner_page.page
    owner_page.goto("/overview")
    p.evaluate("window.pettrackShell = document.querySelector('header')")
    p.locator("[data-action=toggle-profile]").click()
    p.get_by_role("menuitem", name="My Profile").click()
    pw.expect(p.get_by_role("heading", name="My Profile")).to_be_visible()
    assert p.evaluate("window.pettrackShell === document.querySelector('header')")
    p.locator("[data-action=toggle-profile]").click()
    p.get_by_role("menuitem", name="Staff accounts").click()
    p.click("#statusTabs [data-filter=Active]")
    selected = p.locator("#statusTabs [data-filter=Active]")
    assert selected.get_attribute("aria-pressed") == "true"
    assert selected.evaluate("(el) => getComputedStyle(el).backgroundColor") != p.locator(
        "#statusTabs [data-filter=all]").evaluate("(el) => getComputedStyle(el).backgroundColor")
    assert p.locator("#accountRows .pt-avatar").count() == 2
    p.locator("a[href='/reports']").first.click()
    p.click("#rangeBtn")
    p.click("#rangeMenu [data-range=today]")
    pw.expect(p.locator("#rangeLabel")).not_to_contain_text("–")
    p.click("#exportBtn")
    p.select_option("#exportType", "defects")
    pw.expect(p.locator("#exportScopeGroup")).to_be_hidden()
    p.select_option("#exportFormat", "pdf")
    with owner_page.ctx.expect_page() as opened:
        p.click("#prepareBtn")
    report = opened.value
    pw.expect(report.locator("h1")).to_have_text("Defects and discrepancies")
    pw.expect(report.locator(".print-table")).to_contain_text(defect["issue_code"])
    assert report.locator("header img").evaluate("(image) => image.complete && image.naturalWidth > 0")
    report.close()
    assert owner_page.problems == []


@needs_htmx
def test_patch_controls_after_repeated_navigation(owner_page, owner, staff, catalog, admin):
    from conftest import stock
    from test_defects import log
    from test_procurement import make_po, receive_body
    from services.common import today_manila
    from datetime import timedelta

    p = owner_page.page
    incident = log(staff, catalog, qty=1)
    upcoming, late, received = [make_po(owner, catalog) for _ in range(3)]
    for order in [upcoming, late, received]:
        assert owner.post(f"/api/orders/{order['po_id']}/approve").status_code == 200
    # Simulate elapsed time for the overdue fixture.
    admin.execute("UPDATE purchase_orders SET order_date=%s, expected_delivery_date=%s WHERE po_id=%s",
                  (today_manila() - timedelta(days=4), today_manila() - timedelta(days=1), late["po_id"]))
    assert owner.post(f"/api/orders/{received['po_id']}/send").status_code == 200
    assert owner.post(f"/api/orders/{received['po_id']}/receive",
                      receive_body(received, catalog, [("DOG-001", 10, 0, 0), ("CAT-001", 24, 0, 0)])).status_code in (200, 201)
    initial_stock = stock(admin, "DOG-001")
    owner_page.goto("/overview")
    p.evaluate("window.originalHeader = document.querySelector('header')")
    for _ in range(2):
        p.locator("a[href='/inspection']").first.click()
        for tab, ordered in [("awaiting", [late, upcoming]), ("overdue", [late]),
                             ("received", [received]), ("all", [late, upcoming, received])]:
            p.click(f"[data-tab='{tab}']")
            assert [s.split(" · ")[0] for s in p.locator("#deliveriesList h3").all_text_contents()] == [
                o["po_number"] for o in ordered]
        for width in (1440, 768, 390):
            p.set_viewport_size({"width": width, "height": 900})
            bounds = [el.bounding_box() for el in p.locator("#tabs button").all()]
            assert len(bounds) == 4
            assert max(b["width"] for b in bounds) - min(b["width"] for b in bounds) <= 1
            assert {b["height"] for b in bounds} == {40}
        p.set_viewport_size({"width": 1440, "height": 900})
        p.locator("a[href='/reports']").first.click()
        p.click("#exportBtn")
        p.select_option("#exportType", "summary")
        assert p.input_value("#exportFormat") == "pdf" and owner_page.visible("#exportFormatHint")
        assert p.locator("#exportFormat option[value=csv]").evaluate("(o) => o.disabled"), p.locator("#exportFormat").inner_html()
        for value in p.locator("#exportType option").evaluate_all("(opts) => opts.map(o => o.value)"):
            if value != "summary":
                p.select_option("#exportType", value)
                p.select_option("#exportFormat", "csv")
                assert owner_page.hidden("#exportFormatHint")
                p.select_option("#exportFormat", "pdf")
        p.click("[data-close=exportModal]")
        p.locator("a[href='/defects']").first.click()
        for dismiss in ("cancel", "escape"):
            p.click("[data-action=writeoff]")
            assert owner_page.visible("#writeOffDialog") and owner_page.hidden("#detailModal")
            if dismiss == "cancel":
                p.click("#writeOffCancel")
            else:
                p.keyboard.press("Escape")
            assert owner_page.hidden("#writeOffDialog") and owner_page.hidden("#detailModal")
        p.click("[data-action=resolve]")
        p.select_option("#resolution_type", "Credit")
        p.fill("#resolution_notes", "Draft resolution")
        p.click("#detailWriteOff")
        p.keyboard.press("Escape")
        assert owner_page.visible("#detailModal") and owner_page.hidden("#writeOffDialog")
        assert p.input_value("#resolution_notes") == "Draft resolution" and p.input_value("#resolution_type") == "Credit"
        p.keyboard.press("Escape")
        assert stock(admin, "DOG-001") == initial_stock
        assert admin.execute("SELECT status FROM defect_logs WHERE defect_id=%s",
                             (incident["defect_id"],)).fetchone()["status"] == "Open"
    p.click("[data-action=resolve]")
    p.click("#detailWriteOff")
    p.click("#writeOffConfirm")
    pw.expect(p.locator("[data-action=view]")).to_be_visible()
    assert owner_page.hidden("#writeOffDialog") and owner_page.hidden("#detailModal")
    assert stock(admin, "DOG-001") == initial_stock
    assert p.evaluate("window.originalHeader === document.querySelector('header')")
    assert owner_page.problems == []
