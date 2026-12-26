"""Sign-in, per-user saved reports, PDF export, admin page and radar question refusal."""
import base64

import pytest
from fastapi.testclient import TestClient

from app import accounts, main

PNG = (
    "data:image/png;base64,"
    "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg=="
)
ORIGIN = "http://127.0.0.1:3000"


@pytest.fixture
def auth_on(monkeypatch):
    monkeypatch.setattr(main.settings, "auth_required", True)


def browser():
    # https: hosted deploys mark the session cookie Secure, which plain http would drop.
    return TestClient(main.app, base_url="https://testserver", headers={"Origin": ORIGIN})


def signed_in(email, password="correct horse 1"):
    client = browser()
    response = client.post("/api/auth/signup", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    client.headers[accounts.CSRF_HEADER] = response.json()["csrf_token"]
    return client


def report(**changes):
    body = {
        "kind": "simple",
        "module": "Optical Analysis",
        "question": "How much of this area is covered by vegetation?",
        "area": "Near Ahmedabad, India",
        "answer": "Vegetation coverage is 12.3% of valid pixels.",
        "limitations": ["Clouds can affect the result."],
        "credits": ["Contains modified Copernicus Sentinel data 2025"],
        "charts": [{"title": "Coverage", "unit": "%", "bars": [{"label": "Vegetation", "value": 12.3}]}],
        "images": {"Natural colour": PNG, "Vegetation highlight": PNG},
    }
    return {**body, **changes}


def test_pages_need_sign_in(auth_on):
    client = browser()
    assert client.get("/api/reports").status_code == 401
    assert client.post("/api/analysis/plan", json={"question": "How green is it?"}).status_code == 401
    assert client.get("/api/auth/me").json()["user"] is None
    assert client.get("/health").status_code == 200


def test_signup_login_logout_and_cookie_flags(auth_on):
    client = browser()
    response = client.post("/api/auth/signup", json={"email": "Ana@Example.com", "password": "correct horse 1"})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and accounts.SESSION_COOKIE in cookie
    me = client.get("/api/auth/me").json()
    assert me["user"]["email"] == "ana@example.com" and me["user"]["is_admin"] is False
    assert client.post("/api/auth/signup", json={"email": "ana@example.com", "password": "another pass"}).status_code == 409
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").json()["user"] is None
    assert client.post("/api/auth/login", json={"email": "ana@example.com", "password": "wrong password"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "ana@example.com", "password": "correct horse 1"}).status_code == 200
    assert client.get("/api/auth/me").status_code == 200


def test_passwords_are_strongly_hashed(auth_on):
    accounts.create_user("hash@example.com", "a long password")
    with accounts.connect() as db:
        stored = db.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("scrypt$") and "a long password" not in stored
    assert browser().post("/api/auth/signup", json={"email": "short@example.com", "password": "1234567"}).status_code == 400


def test_login_is_rate_limited(auth_on):
    accounts.create_user("rate@example.com", "right password")
    client = browser()
    for _ in range(accounts.LOGIN_MAX_FAILURES_PER_EMAIL):
        assert client.post("/api/auth/login", json={"email": "rate@example.com", "password": "nope nope"}).status_code == 401
    blocked = client.post("/api/auth/login", json={"email": "rate@example.com", "password": "right password"})
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers


def test_writes_need_csrf_token_and_same_origin(auth_on):
    client = signed_in("csrf@example.com")
    token = client.headers.pop(accounts.CSRF_HEADER)
    assert client.put("/api/reports/report-0001", json=report()).status_code == 403
    client.headers[accounts.CSRF_HEADER] = token
    assert client.put("/api/reports/report-0001", json=report()).status_code == 200
    foreign = client.put("/api/reports/report-0002", json=report(), headers={"Origin": "https://evil.example"})
    assert foreign.status_code == 403


def test_reports_crud_and_pdf(auth_on):
    client = signed_in("crud@example.com")
    assert client.put("/api/reports/report-0001", json=report()).status_code == 200
    listed = client.get("/api/reports").json()
    assert [item["id"] for item in listed] == ["report-0001"]
    assert listed[0]["images"] == ["Natural colour", "Vegetation highlight"]
    assert listed[0]["charts"][0]["bars"][0]["value"] == 12.3
    opened = client.get("/api/reports/report-0001").json()
    assert opened["answer"].startswith("Vegetation") and opened["images"]["Natural colour"].startswith("data:image/png")
    thumb = client.get("/api/reports/report-0001/images/Natural colour")
    assert thumb.status_code == 200 and thumb.content.startswith(b"\x89PNG")
    pdf = client.get("/api/reports/report-0001/pdf")
    assert pdf.status_code == 200 and pdf.headers["content-type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF") and "attachment" in pdf.headers["content-disposition"]
    assert pdf.content.count(b"/Subtype /Image") >= 1
    # Updating keeps one report and never drops stored pictures (saves can arrive out of order).
    assert client.put("/api/reports/report-0001", json=report(answer="Updated answer", images={})).status_code == 200
    assert client.get("/api/reports").json()[0]["answer"] == "Updated answer"
    assert client.get("/api/reports").json()[0]["images"] == ["Natural colour", "Vegetation highlight"]
    assert client.delete("/api/reports/report-0001").status_code == 200
    assert client.get("/api/reports").json() == []
    assert client.get("/api/reports/report-0001/images/Natural colour").status_code == 404


def test_pdf_contains_readable_report_text():
    import io
    from pypdf import PdfReader
    from app.report_pdf import render_pdf

    body = report(created_at="2026-12-08T10:00:00Z", answer="Water covers 4.2% → low — ok")
    images = [(name, *accounts.decode_image(url)) for name, url in body.pop("images").items()]
    pdf = render_pdf(body, images)
    # Unicode fonts are embedded, so read the text back the way a PDF viewer does.
    text = "\n".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    for expected in ("Optical Analysis", "Water covers 4.2% → low — ok", "Near Ahmedabad", "Copernicus",
                     "08 Dec 2026", "Limitations", "Graphs"):
        assert expected in text, expected


def test_report_rejects_non_image_data(auth_on):
    client = signed_in("bad@example.com")
    bad = report(images={"x": "data:image/png;base64," + base64.b64encode(b"<script>").decode()})
    assert client.put("/api/reports/report-0001", json=bad).status_code == 422
    assert client.put("/api/reports/../etc", json=report()).status_code in (404, 405)


def test_users_cannot_touch_each_others_reports(auth_on):
    alice, bob = signed_in("alice@example.com"), signed_in("bob@example.com")
    assert alice.put("/api/reports/shared-id-01", json=report(answer="Alice result")).status_code == 200
    assert bob.get("/api/reports").json() == []
    assert bob.get("/api/reports/shared-id-01").status_code == 404
    assert bob.get("/api/reports/shared-id-01/pdf").status_code == 404
    assert bob.get("/api/reports/shared-id-01/images/Natural colour").status_code == 404
    assert bob.delete("/api/reports/shared-id-01").status_code == 404
    # Same id saved by Bob is his own report; Alice's stays untouched.
    assert bob.put("/api/reports/shared-id-01", json=report(answer="Bob result")).status_code == 200
    assert alice.get("/api/reports/shared-id-01").json()["answer"] == "Alice result"
    assert bob.get("/api/reports/shared-id-01").json()["answer"] == "Bob result"


def test_admin_lists_users_with_report_counts_and_deletes_users(auth_on, monkeypatch):
    monkeypatch.setenv("SATQUERY_ADMIN_PASSWORD", "Owl-Kite-Sunrise-42")
    assert accounts.main(["create-admin", "--email", "admin@satquery.local"]) == 0
    user = signed_in("user@example.com")
    user.put("/api/reports/report-0001", json=report())
    user.put("/api/reports/report-0002", json=report())
    assert user.get("/api/admin/users").status_code == 403
    admin = browser()
    login = admin.post("/api/auth/login", json={"email": "admin@satquery.local", "password": "Owl-Kite-Sunrise-42"})
    assert login.status_code == 200 and login.json()["user"]["is_admin"] is True
    admin.headers[accounts.CSRF_HEADER] = login.json()["csrf_token"]
    users = {row["email"]: row for row in admin.get("/api/admin/users").json()}
    assert users["user@example.com"]["reports"] == 2 and users["admin@satquery.local"]["is_admin"]
    # The admin is also a normal user with their own reports.
    assert admin.put("/api/reports/admin-report1", json=report()).status_code == 200
    assert admin.get("/api/reports").json()[0]["id"] == "admin-report1"
    assert admin.delete(f"/api/admin/users/{users['admin@satquery.local']['id']}").status_code == 400
    assert admin.delete(f"/api/admin/users/{users['user@example.com']['id']}").status_code == 200
    assert user.get("/api/reports").status_code == 401
    assert "user@example.com" not in {row["email"] for row in admin.get("/api/admin/users").json()}


def test_admin_seed_from_environment(monkeypatch):
    from pydantic import SecretStr
    monkeypatch.setattr(main.settings, "satquery_admin_email", "admin@satquery.local")
    monkeypatch.setattr(main.settings, "satquery_admin_password", SecretStr("Seeded-Kite-Sunrise-42"))
    accounts.seed_admin_from_env()
    assert accounts.authenticate("admin@satquery.local", "Seeded-Kite-Sunrise-42")["is_admin"] is True


def test_demo_mode_needs_no_sign_in_and_has_no_accounts(auth_on, monkeypatch):
    monkeypatch.setattr(main.settings, "satquery_demo", True)
    client = browser()
    me = client.get("/api/auth/me").json()
    assert me["demo"] is True and me["user"]["is_admin"] is False
    assert client.post("/api/auth/signup", json={"email": "x@example.com", "password": "12345678"}).status_code == 403
    sar = client.post("/api/analysis/sar", json={"question": "Is there flood water?"})
    assert sar.status_code == 200 and sar.json()["intent"] == "surface_water"
    pdf = client.post("/api/reports/pdf", json=report())
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")


@pytest.mark.parametrize(
    "question,index,intent",
    [
        ("Is there surface water or a flood signal?", None, "surface_water"),
        ("Where are rough surfaces such as buildings or rocks?", None, "infrastructure"),
        ("Analyze infrastructure with SAR radar", "ndbi", "infrastructure"),
        ("anything", "ndwi", "surface_water"),
        ("Is there flood water? Check with SAR radar", "ndbi", "surface_water"),
    ],
)
def test_demo_sar_answers_follow_the_chosen_question(monkeypatch, question, index, intent):
    monkeypatch.setattr(main.settings, "satquery_demo", True)
    response = TestClient(main.app).post("/api/analysis/sar", json={"question": question, "analysis_index": index})
    assert response.status_code == 200 and response.json()["intent"] == intent


@pytest.mark.parametrize(
    "question,index",
    [
        ("Analyze radar backscatter", None),
        ("How much soil moisture does radar see?", None),
        ("Compare buildings and water", None),
        ("Is it forest or water?", "ndvi"),
    ],
)
def test_sar_refuses_unsupported_questions(question, index):
    from fastapi import HTTPException
    from app.sar_questions import sar_target

    with pytest.raises(HTTPException) as raised:
        sar_target(question, index)
    assert raised.value.status_code == 422
    response = TestClient(main.app).post(
        "/api/analysis/sar",
        json={"west": 72.5, "south": 22.9, "east": 72.6, "north": 23.0, "date_from": "2025-01-01",
              "date_to": "2025-03-31", "question": question, "analysis_index": index},
    )
    assert response.status_code == 422 and "Optical Analysis" in response.json()["detail"]


def test_owner_gets_a_real_png_for_a_saved_picture(auth_on):
    from PIL import Image as PILImage
    import io as _io

    client = signed_in("thumbs@example.com")
    assert client.put("/api/reports/thumb-report", json=report()).status_code == 200
    for name in client.get("/api/reports").json()[0]["images"]:
        response = client.get(f"/api/reports/thumb-report/images/{name}")
        assert response.status_code == 200 and response.headers["content-type"] == "image/png"
        with PILImage.open(_io.BytesIO(response.content)) as picture:
            picture.load()
            assert picture.format == "PNG" and picture.size == (2, 2)
    # Not signed in: no picture.
    assert browser().get("/api/reports/thumb-report/images/Natural colour").status_code == 401


def _hours_left(token):
    from datetime import datetime

    with accounts.connect() as db:
        row = db.execute(
            "SELECT expires_at FROM sessions WHERE token_hash = ?", (accounts._token_hash(token),)
        ).fetchone()
    return (datetime.fromisoformat(row["expires_at"]) - accounts._now()).total_seconds() / 3600


@pytest.mark.parametrize("mode", ["signup", "login"])
@pytest.mark.parametrize("remember", [None, True, False])
def test_keep_me_signed_in_sets_the_session_length(auth_on, mode, remember):
    client = browser()
    body = {"email": f"keep-{mode}-{remember}@example.com", "password": "correct horse 1"}
    if mode == "login":
        assert client.post("/api/auth/signup", json=body).status_code == 200
        client = browser()
    if remember is not None:
        body["remember"] = remember
    response = client.post(f"/api/auth/{mode}", json=body)
    assert response.status_code == 200, response.text
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "path=/" in cookie
    hours = _hours_left(client.cookies.get(accounts.SESSION_COOKIE))
    if remember is False:
        assert "max-age" not in cookie and "expires" not in cookie
        assert 11.9 < hours <= accounts.SHORT_SESSION_HOURS
    else:
        assert f"max-age={accounts.SESSION_DAYS * 86400}" in cookie
        assert 24 * accounts.SESSION_DAYS - 0.1 < hours <= 24 * accounts.SESSION_DAYS
    # Using the site never re-issues the cookie, so a short session cannot become a long one.
    seen = client.get("/api/auth/me")
    assert seen.json()["user"] and "set-cookie" not in seen.headers
    assert abs(_hours_left(client.cookies.get(accounts.SESSION_COOKIE)) - hours) < 0.1


def test_short_session_ends_after_its_hours(auth_on, monkeypatch):
    from datetime import timedelta

    client = browser()
    body = {"email": "short-end@example.com", "password": "correct horse 1", "remember": False}
    assert client.post("/api/auth/signup", json=body).status_code == 200
    assert client.get("/api/auth/me").json()["user"]
    later = accounts._now() + timedelta(hours=accounts.SHORT_SESSION_HOURS, minutes=1)
    monkeypatch.setattr(accounts, "_now", lambda: later)
    assert client.get("/api/auth/me").json()["user"] is None
