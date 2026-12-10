"""Authentication, sessions, throttling, account provisioning and password reset."""
import json

from conftest import OWNER_EMAIL, OWNER_PW, OWNER_USERNAME, STAFF_EMAIL, STAFF_PW, STAFF_USERNAME, ApiClient


def test_login_page_has_no_prefilled_credentials(anon):
    html = anon.get("/login").get_data(as_text=True)
    assert "jeolee" not in html.lower()
    assert 'value="' + OWNER_EMAIL not in html
    assert 'type="password"' in html and "OwnerDemo" not in html


def test_login_success_and_wrong_password(anon, users, admin):
    bad = anon.login(OWNER_USERNAME, "wrong-password-1")
    assert bad.status_code in (400, 401, 422)
    assert "Incorrect username or password" in bad.get_data(as_text=True)
    ok = anon.login(OWNER_USERNAME.upper(), OWNER_PW)        # usernames are case-insensitive
    assert ok.status_code == 302 and ok.headers["Location"].endswith("/overview")
    assert anon.get("/overview").status_code == 200
    row = admin.execute("SELECT password_hash FROM users WHERE email = %s", (OWNER_EMAIL,)).fetchone()
    assert OWNER_PW not in row["password_hash"] and row["password_hash"].startswith(("scrypt:", "pbkdf2:"))


def test_unknown_email_gives_same_message(anon, users):
    r = anon.login("nobody@pettrack.example", "whatever-123")
    assert "Incorrect username or password" in r.get_data(as_text=True)
    r = anon.login("nobody", "whatever-123")
    assert "Incorrect username or password" in r.get_data(as_text=True)


def test_throttling_locks_after_repeated_failures(anon, users, app):
    limit = app.config["LOGIN_MAX_FAILURES"]
    for _ in range(limit):
        anon.login(STAFF_USERNAME, "wrong-password-1")
    r = anon.login(STAFF_USERNAME, STAFF_PW)                  # even the right password is refused now
    assert r.status_code == 429
    assert "Too many sign-in attempts" in r.get_data(as_text=True)


def test_logout_requires_post_and_csrf(owner):
    assert owner.get("/logout").status_code == 405
    r = owner.c.post("/logout")                               # no CSRF token
    assert r.status_code == 400
    r = owner.post("/logout")
    assert r.status_code == 302
    assert owner.get("/overview").status_code == 302          # back to login


def test_api_without_session_returns_401_json(anon):
    r = anon.get("/api/products", headers={"Accept": "application/json"})
    assert r.status_code == 401 and r.is_json


def test_htmx_request_without_session_redirects_not_swaps_login(anon):
    r = anon.get("/products", headers={"HX-Request": "true"})
    assert r.status_code == 401
    assert r.headers.get("HX-Redirect", "").startswith("/login")
    assert "<form" not in r.get_data(as_text=True)          # login page is never inserted into <main>


def test_idle_session_expires(owner, app):
    with owner.c.session_transaction() as s:
        s["last_seen"] = s["last_seen"] - (app.config["IDLE_TIMEOUT_MINUTES"] * 60 + 5)
    r = owner.get("/overview")
    assert r.status_code == 302 and "expired=1" in r.headers["Location"]


def test_remember_me_sets_persistent_cookie(anon, users):
    r = anon.login(OWNER_USERNAME, OWNER_PW, remember=True)
    cookie = r.headers.get("Set-Cookie", "")
    assert "Expires=" in cookie and "HttpOnly" in cookie and "SameSite=Lax" in cookie
    r2 = ApiClient(anon.c.application.test_client()).login(OWNER_USERNAME, OWNER_PW)
    assert "Expires=" not in r2.headers.get("Set-Cookie", "")


def test_register_creates_pending_staff_even_if_role_is_posted(anon, admin):
    token = anon.csrf()
    r = anon.c.post("/register", data={"full_name": "New Helper", "username": "helper", "email": "helper@pettrack.example",
                                       "password": "HelperPass2026", "confirm_password": "HelperPass2026",
                                       "role": "Owner", "csrf_token": token})
    assert r.status_code == 302
    u = admin.execute("SELECT role, account_status FROM users WHERE email = 'helper@pettrack.example'").fetchone()
    assert (u["role"], u["account_status"]) == ("Staff", "Pending")
    r = anon.login("helper", "HelperPass2026")
    assert "waiting for the shop owner" in r.get_data(as_text=True)


def test_owner_creates_staff_with_temporary_password_and_forced_change(owner, app, admin):
    r = owner.post("/api/accounts", {"full_name": "Counter Staff", "email": "counter@pettrack.example", "role": "Owner"})
    assert r.status_code == 201
    data = r.get_json()["data"]
    assert data["user"]["role"] == "Staff"                    # role cannot be chosen through the API
    temp = data["temporary_password"]
    audit = admin.execute("SELECT details FROM audit_log WHERE action = 'account.create'").fetchone()["details"]
    assert temp not in json.dumps(audit)                      # never log passwords

    newbie = ApiClient(app.test_client())
    assert data["user"]["username"] == "counter"              # suggested from the full name
    assert newbie.login("counter", temp).status_code == 302
    assert newbie.get("/products").headers["Location"].endswith("/account/password")
    api = newbie.get("/api/products", headers={"Accept": "application/json"})
    assert api.status_code == 403 and api.get_json()["code"] == "password_change_required"
    token = newbie._token()
    r = newbie.c.post("/account/password", data={"current_password": temp, "new_password": "BrandNew2026",
                                                 "confirm_password": "BrandNew2026", "csrf_token": token})
    assert r.status_code == 302
    assert newbie.get("/products").status_code == 200


def test_owner_reset_password_invalidates_sessions(owner, staff, users):
    sid = users["staff"]["user_id"]
    r = owner.post(f"/api/accounts/{sid}/reset-password")
    assert r.status_code == 200 and len(r.get_json()["data"]["temporary_password"]) >= 10
    assert staff.get("/overview").status_code == 302          # signed out everywhere


def test_owner_cannot_reset_other_owner_or_disable_last_owner(owner, admin, users):
    from services.auth import hash_password
    other = admin.execute("""INSERT INTO users (full_name, username, email, password_hash, role)
                             VALUES ('Second Owner', 'owner2', 'owner2@pettrack.example', %s, 'Owner') RETURNING user_id""",
                          (hash_password("Owner2Pass2026"),)).fetchone()["user_id"]
    assert owner.post(f"/api/accounts/{other}/reset-password").status_code == 409
    assert owner.post(f"/api/accounts/{users['owner']['user_id']}/status", {"status": "Disabled"}).status_code == 409


def test_disabled_account_cannot_sign_in_and_is_signed_out(owner, staff, users):
    sid = users["staff"]["user_id"]
    assert owner.post(f"/api/accounts/{sid}/status", {"status": "Disabled"}).status_code == 200
    assert staff.get("/overview").status_code == 302
    r = ApiClient(staff.c.application.test_client()).login(STAFF_USERNAME, STAFF_PW)
    assert "disabled" in r.get_data(as_text=True)


def test_change_password_rejects_weak_password(owner):
    token = owner._token()
    r = owner.c.post("/account/password", data={"current_password": OWNER_PW, "new_password": "short",
                                                "confirm_password": "short", "csrf_token": token})
    assert "at least 10" in r.get_data(as_text=True).lower() or r.status_code in (200, 422)
