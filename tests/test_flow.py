from datetime import datetime, timedelta, timezone

from app.db import SessionLocal
from app.models import AuthSession, now


def make_event(client, h, **kw):
    body = {"title": "Sarah and John's Wedding", "type": "wedding", "target_amount": 5_000_000,
            "for_whom": "Sarah and John", "description": "Help us celebrate.",
            "payment_instructions": "Mobile Money: 0700 000 000 (Treasurer Ann)"}
    body.update(kw)
    r = client.post("/v1/events", headers=h, json=body)
    assert r.status_code == 200, r.text
    return r.json()


def add_person(client, h, event_id, name, pledge):
    r = client.post(f"/v1/events/{event_id}/contributors", headers=h, json={"name": name, "pledged_amount": pledge})
    assert r.status_code == 200, r.text
    return r.json()


def test_login_and_free_year(client, login):
    h = login("owner@example.com")
    me = client.get("/v1/me", headers=h).json()
    until = datetime.fromisoformat(me["premium_until"])
    if until.tzinfo is None:
        until = until.replace(tzinfo=timezone.utc)
    assert timedelta(days=364) < until - datetime.now(timezone.utc) < timedelta(days=366)


def test_login_session_persists_until_manual_logout(client, login):
    headers = login("persistent@example.com")
    with SessionLocal() as db:
        session = db.query(AuthSession).one()
        session.created_at = now() - timedelta(days=365 * 5)
        db.commit()

    assert client.get("/v1/me", headers=headers).status_code == 200
    assert client.post("/v1/auth/logout", headers=headers).status_code == 200
    assert client.get("/v1/me", headers=headers).status_code == 401


def test_wrong_code_and_lockout(client, codes):
    client.post("/v1/auth/request-code", json={"email": "a@example.com"})
    for _ in range(5):
        assert client.post("/v1/auth/verify-code", json={"email": "a@example.com", "code": "000000"}).status_code == 400
    # even the right code no longer works after 5 failures
    assert client.post("/v1/auth/verify-code", json={"email": "a@example.com", "code": codes["a@example.com"]}).status_code == 400


def test_code_rate_limit(client, codes):
    for _ in range(5):
        assert client.post("/v1/auth/request-code", json={"email": "r@example.com"}).status_code == 200
    assert client.post("/v1/auth/request-code", json={"email": "r@example.com"}).status_code == 429


def test_requires_token(client):
    assert client.get("/v1/events").status_code in (401, 403)
    assert client.get("/v1/events", headers={"Authorization": "Bearer nonsense"}).status_code == 401


def test_money_math(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    joan = add_person(client, h, ev["id"], "Joan", 100_000)
    peter = add_person(client, h, ev["id"], "Peter", 200_000)
    add_person(client, h, ev["id"], "Gift Giver", 0)

    client.post(f"/v1/contributors/{joan['id']}/payments", headers=h, json={"amount": 50_000})
    r = client.post(f"/v1/contributors/{peter['id']}/payments", headers=h, json={"amount": 250_000})  # overpaid
    t = r.json()
    assert t["pledged"] == 300_000
    assert t["collected"] == 300_000
    assert t["outstanding"] == 50_000          # overpayment must not cancel Joan's balance
    assert t["percent"] == 100
    assert t["contributors"] == 3

    detail = client.get(f"/v1/events/{ev['id']}", headers=h).json()
    assert detail["goal_percent"] == 6
    rows = {c["name"]: c for c in detail["contributors"]}
    assert rows["Joan"]["balance"] == 50_000
    assert rows["Peter"]["balance"] == 0


def test_goal_progress_without_a_target(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h, target_amount=0)

    detail = client.get(f"/v1/events/{ev['id']}", headers=h).json()
    assert detail["goal_percent"] == 0


def test_soft_delete_payment(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    c = add_person(client, h, ev["id"], "Joan", 100_000)
    client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": 40_000})
    history = client.get(f"/v1/contributors/{c['id']}/payments", headers=h).json()
    assert history[0]["amount"] == 40_000 and history[0]["method"] == "cash"
    pid = client.get(f"/v1/contributors/{c['id']}/payments", headers=h).json()[0]["id"]
    assert client.delete(f"/v1/payments/{pid}", headers=h).status_code == 200
    assert client.get(f"/v1/contributors/{c['id']}/payments", headers=h).json() == []
    assert client.get(f"/v1/events/{ev['id']}", headers=h).json()["collected"] == 0
    assert client.delete(f"/v1/payments/{pid}", headers=h).status_code == 404


def test_validation(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    c = add_person(client, h, ev["id"], "Joan", 100)
    assert client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": 0}).status_code == 422
    assert client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": -5}).status_code == 422
    assert client.post("/v1/events", headers=h, json={"title": "x"}).status_code == 422
    assert client.post("/v1/events", headers=h, json={"title": "Good title", "type": "party"}).status_code == 422


def test_privacy_modes_on_public_page(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    zeb = add_person(client, h, ev["id"], "Zebedee Secretname", 100_000)
    other = add_person(client, h, ev["id"], "Other Person", 50_000)
    client.post(f"/v1/contributors/{zeb['id']}/payments", headers=h, json={"amount": 77_777})
    client.post(f"/v1/contributors/{other['id']}/payments", headers=h, json={"amount": 11_111})
    token = ev["share_url"].rsplit("/", 1)[1]

    # default: totals only. The total (88,888) shows, but no person or individual amount does.
    page = client.get(f"/s/{token}")
    assert page.status_code == 200
    assert "UGX 88,888" in page.text
    assert "Goal progress" in page.text
    assert "UGX 5,000,000" in page.text and "2%" in page.text
    assert "Zebedee" not in page.text and "Other Person" not in page.text
    assert "77,777" not in page.text and "11,111" not in page.text
    assert "How to give" in page.text and "Treasurer Ann" in page.text

    # names mode: names appear, individual amounts do not
    client.post(f"/v1/events/{ev['id']}/share", headers=h, json={"mode": "names"})
    page = client.get(f"/s/{token}").text
    assert "Zebedee Secretname" in page and "Other Person" in page
    assert "77,777" not in page and "11,111" not in page

    # amounts mode: names and individual amounts
    client.post(f"/v1/events/{ev['id']}/share", headers=h, json={"mode": "amounts"})
    page = client.get(f"/s/{token}").text
    assert "Zebedee Secretname" in page and "UGX 77,777" in page and "UGX 11,111" in page


def test_public_page_escapes_html(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h, description="<script>alert(1)</script>", payment_instructions="<b>x</b>")
    client.post(f"/v1/events/{ev['id']}/share", headers=h, json={"mode": "names"})
    c = add_person(client, h, ev["id"], "<img src=x onerror=alert(1)>", 10)
    client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": 5})
    page = client.get("/s/" + ev["share_url"].rsplit("/", 1)[1]).text
    assert "<script>alert(1)</script>" not in page
    assert "<img src=x" not in page


def test_reset_link_and_inactive_page(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    old = ev["share_url"].rsplit("/", 1)[1]
    new = client.post(f"/v1/events/{ev['id']}/share", headers=h, json={"mode": "totals", "reset": True}).json()["url"].rsplit("/", 1)[1]
    assert new != old
    r = client.get(f"/s/{old}")
    assert r.status_code == 404 and "This link is not active" in r.text
    assert client.get(f"/s/{new}").status_code == 200


def test_closed_event_banner(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    client.post(f"/v1/events/{ev['id']}/status", headers=h, json={"status": "closed"})
    assert "This event has closed" in client.get("/s/" + ev["share_url"].rsplit("/", 1)[1]).text


def test_committee_access(client, login):
    owner = login("owner@example.com")
    helper = login("helper@example.com")
    stranger = login("stranger@example.com")
    ev = make_event(client, owner)

    assert client.get(f"/v1/events/{ev['id']}", headers=helper).status_code == 404
    assert client.post(f"/v1/events/{ev['id']}/members", headers=owner, json={"email": "Helper@Example.com"}).status_code == 200

    # helper now sees it, can add people, but cannot delete or share-reset
    assert [e["id"] for e in client.get("/v1/events", headers=helper).json()] == [ev["id"]]
    assert add_person(client, helper, ev["id"], "Added by helper", 10)["name"] == "Added by helper"
    assert client.delete(f"/v1/events/{ev['id']}", headers=helper).status_code == 404
    assert client.post(f"/v1/events/{ev['id']}/share", headers=helper, json={"mode": "names"}).status_code == 404
    assert client.post(f"/v1/events/{ev['id']}/members", headers=helper, json={"email": "x@example.com"}).status_code == 404

    # strangers see nothing
    assert client.get(f"/v1/events/{ev['id']}", headers=stranger).status_code == 404
    assert client.get("/v1/events", headers=stranger).json() == []

    members = client.get(f"/v1/events/{ev['id']}/members", headers=owner).json()
    assert {m["email"] for m in members} == {"owner@example.com", "helper@example.com"}


def test_cannot_touch_other_peoples_records(client, login):
    a = login("a@example.com")
    b = login("b@example.com")
    ev = make_event(client, a)
    c = add_person(client, a, ev["id"], "Joan", 100)
    assert client.post(f"/v1/contributors/{c['id']}/payments", headers=b, json={"amount": 5}).status_code == 404
    assert client.patch(f"/v1/contributors/{c['id']}", headers=b, json={"name": "Hacked"}).status_code == 404
    assert client.delete(f"/v1/contributors/{c['id']}", headers=b).status_code == 404


def test_updates_and_activity(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    c = add_person(client, h, ev["id"], "Joan", 100_000)
    client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": 25_000, "method": "mobile_money"})
    client.post(f"/v1/events/{ev['id']}/updates", headers=h, json={"title": "Thank you", "body": "Week one done."})

    ups = client.get(f"/v1/events/{ev['id']}/updates", headers=h).json()
    assert ups[0]["title"] == "Thank you"
    assert "Thank you" in client.get("/s/" + ev["share_url"].rsplit("/", 1)[1]).text

    act = client.get("/v1/activity", headers=h).json()
    assert len(act) == 1 and act[0]["name"] == "Joan" and act[0]["amount"] == 25_000


def test_profile_and_organizer_name(client, login):
    h = login("owner@example.com")
    client.patch("/v1/me", headers=h, json={"display_name": "Sarah"})
    ev = make_event(client, h)
    assert ev["organizer"] == "Sarah"
    assert "Organized by Sarah" in client.get("/s/" + ev["share_url"].rsplit("/", 1)[1]).text


def test_delete_account_removes_everything(client, login):
    h = login("owner@example.com")
    ev = make_event(client, h)
    c = add_person(client, h, ev["id"], "Joan", 100)
    client.post(f"/v1/contributors/{c['id']}/payments", headers=h, json={"amount": 5})
    token = ev["share_url"].rsplit("/", 1)[1]
    assert client.delete("/v1/me", headers=h).status_code == 200
    assert client.get("/v1/me", headers=h).status_code == 401
    assert client.get(f"/s/{token}").status_code == 404


def test_static_pages(client):
    assert client.get("/health").json() == {"ok": True}
    assert "mpenziHazina" in client.get("/").text
    assert "Privacy" in client.get("/privacy").text
    assert client.get("/static/favicon.ico").status_code == 200
    assert client.get("/static/logo-full-transparent.png").status_code == 200


def test_flutter_web_cors_preflight(client):
    response = client.options(
        "/v1/me",
        headers={
            "Origin": "http://localhost:54321",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:54321"
