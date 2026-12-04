import io

import pandas as pd
import pytest

from tests.conftest import login


def ask(client, h, q, cid=None):
    r = client.post("/api/chat/ask", json={"question": q, "conversation_id": cid}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- auth & roles
def test_login_and_me(client, admin_h):
    assert client.post("/api/auth/login", json={"email": "admin@company.com", "password": "wrong"}).status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/dashboard", headers={"Authorization": "Bearer junk"}).status_code == 401
    me = client.get("/api/auth/me", headers=admin_h).json()
    assert me["role"] == "admin"


@pytest.mark.parametrize("method,url", [("get", "/api/users"), ("get", "/api/data/uploads"),
                                        ("post", "/api/data/clear"), ("put", "/api/settings")])
def test_admin_only_endpoints(client, manager_h, sp_h, method, url):
    for h in (manager_h, sp_h):
        r = getattr(client, method)(url, headers=h, **({"json": {}} if method == "put" else {}))
        assert r.status_code == 403


def test_dashboard_scoped(client, admin_h, manager_h, sp_h):
    admin = client.get("/api/dashboard", headers=admin_h).json()
    mgr = client.get("/api/dashboard", headers=manager_h).json()
    sp = client.get("/api/dashboard", headers=sp_h).json()
    assert {r["name"] for r in mgr["team_performance"]} == {"Dhaka"}
    assert {r["name"] for r in sp["top_salespeople"]} <= {"Rahim Ahmed"}
    assert sp["team_performance"] == []
    assert admin["kpis"]["revenue"] >= mgr["kpis"]["revenue"] >= sp["kpis"]["revenue"]
    dhaka = client.get("/api/reports", params={"type": "summary", "team": "Dhaka"}, headers=admin_h).json()
    assert dhaka["result"]["metrics"]["revenue"] == mgr["kpis"]["revenue"]


def test_reports_permissions_and_export(client, admin_h, manager_h, sp_h):
    assert client.get("/api/reports", params={"type": "summary", "team": "Sylhet"}, headers=manager_h).status_code == 403
    assert client.get("/api/reports", params={"type": "salesperson", "salesperson": "Sabbir Rahman"},
                      headers=sp_h).status_code == 403
    r = client.get("/api/reports", params={"type": "salesperson", "period": "last_month"}, headers=manager_h).json()
    assert r["result"]["rows"] and all(v for v in r["visuals"])
    csv = client.get("/api/reports/export", params={"type": "product", "period": "last_month"}, headers=admin_h)
    assert csv.status_code == 200 and "Period:" in csv.text and "Revenue" in csv.text
    for t in ("daily", "weekly", "monthly", "yearly", "team", "customer", "category", "target_salesperson",
              "target_team", "target_company"):
        assert client.get("/api/reports", params={"type": t, "period": "this_year"}, headers=admin_h).status_code == 200
    perf = client.get("/api/performance", headers=sp_h).json()
    assert [r["name"] for r in perf["salespeople"]["rows"]] == ["Rahim Ahmed"]
    assert perf["teams"] is None


# ----------------------------------------------------------------------- chat
def test_chat_rules_engine_answers(client, admin_h):
    j = ask(client, admin_h, "Who is our top-performing salesperson this month?")
    m = j["message"]
    top = client.get("/api/reports", params={"type": "salesperson"}, headers=admin_h).json()["result"]["rows"][0]
    assert top["name"] in m["content"]
    assert f"{top['revenue']:,.2f}" in m["content"]
    assert {v["type"] for v in m["payload"]["visuals"]} == {"bar", "table"}
    assert m["payload"]["context"]["periods"]
    # follow-up keeps the intent and changes the period
    j2 = ask(client, admin_h, "what about last month?", j["conversation_id"])
    assert "Top salesperson" in j2["message"]["content"]
    assert j2["message"]["payload"]["context"]["periods"][0] == \
        client.get("/api/reports", params={"type": "summary", "period": "last_month"}, headers=admin_h).json()["result"]["meta"]["period"]["label"]
    conv = client.get(f"/api/chat/conversations/{j['conversation_id']}", headers=admin_h).json()
    assert len(conv["messages"]) == 4


def test_chat_respects_permissions(client, manager_h, sp_h):
    m = ask(client, manager_h, "Show me the sales of the Sylhet team this month")["message"]
    assert "permission" in m["content"].lower()
    m = ask(client, sp_h, "Who is the top salesperson this month?")["message"]
    for other in ("Sabbir Rahman", "Nusrat Jahan", "Kamal Hasan"):
        assert other not in m["content"]


def test_chat_no_data_is_explicit(client, admin_h):
    m = ask(client, admin_h, "What were total sales in 2019?")["message"]
    assert "no sales records" in m["content"].lower()
    assert m["payload"]["visuals"] == []


def test_chat_unclear_asks_to_rephrase(client, admin_h):
    m = ask(client, admin_h, "banana")["message"]
    assert "rephrase" in m["content"].lower()


def test_conversations_are_private(client, admin_h, sp_h):
    cid = ask(client, admin_h, "total sales today")["conversation_id"]
    assert client.get(f"/api/chat/conversations/{cid}", headers=sp_h).status_code == 404


# ---------------------------------------------------------------------- import
def _csv(rows):
    return pd.DataFrame(rows).to_csv(index=False).encode()


def test_sales_upload_validation_and_dedup(client, admin_h):
    rows = [
        {"Date": "2026-01-05", "Invoice No": "UP-1", "Sales Rep": "New Person", "Team": "Rangpur",
         "Client": "Test Client", "Item": "Widget", "Qty": 2, "Price": 100, "Total": 200},
        {"Date": "05/01/2026", "Invoice No": "UP-2", "Sales Rep": "New Person", "Team": "Rangpur",
         "Client": "Test Client", "Item": "Widget", "Qty": 1, "Price": 100, "Total": ""},
        {"Date": "not a date", "Invoice No": "UP-3", "Sales Rep": "New Person", "Team": "Rangpur",
         "Client": "Test Client", "Item": "Widget", "Qty": 1, "Price": 100, "Total": 100},
        {"Date": "2026-01-06", "Invoice No": "UP-4", "Sales Rep": "", "Team": "Rangpur",
         "Client": "Test Client", "Item": "Widget", "Qty": 1, "Price": 100, "Total": 100},
        {"Date": "2026-01-06", "Invoice No": "UP-5", "Sales Rep": "New Person", "Team": "Rangpur",
         "Client": "Test Client", "Item": "Widget", "Qty": -1, "Price": 100, "Total": -100},
    ]
    files = {"file": ("sales.csv", _csv(rows), "text/csv")}
    dry = client.post("/api/data/upload/sales?dry_run=true", files=files, headers=admin_h).json()
    assert dry["rows_imported"] == 2 and dry["rows_rejected"] == 3
    r = client.post("/api/data/upload/sales", files={"file": ("sales.csv", _csv(rows), "text/csv")}, headers=admin_h)
    body = r.json()
    assert body["rows_imported"] == 2 and body["rows_rejected"] == 3, body
    assert {e["row"] for e in body["errors"]} == {4, 5, 6}
    assert body["insights"]["revenue"] == 300.0
    assert "Rangpur" in body["created"]["teams"]
    again = client.post("/api/data/upload/sales", files={"file": ("sales.csv", _csv(rows), "text/csv")},
                        headers=admin_h).json()
    assert again["rows_imported"] == 0 and again["rows_skipped"] == 2
    rep = client.get("/api/reports", params={"type": "summary", "team": "Rangpur", "start_date": "2026-01-01",
                                             "end_date": "2026-01-31"}, headers=admin_h).json()
    assert rep["result"]["metrics"]["revenue"] == 300.0


def test_upload_excel_and_bad_files(client, admin_h):
    buf = io.BytesIO()
    pd.DataFrame([{"Order Date": "2026-02-01", "Order ID": "XL-1", "Salesperson": "New Person",
                   "Customer": "Test Client", "Product": "Gadget", "Amount": 555.5}]).to_excel(buf, index=False)
    r = client.post("/api/data/upload/sales", headers=admin_h,
                    files={"file": ("s.xlsx", buf.getvalue(),
                                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")})
    assert r.status_code == 200 and r.json()["rows_imported"] == 1
    bad = client.post("/api/data/upload/sales", headers=admin_h,
                      files={"file": ("x.csv", b"Foo,Bar\n1,2\n", "text/csv")})
    assert bad.status_code == 400 and "Missing required column" in bad.json()["detail"]
    assert client.post("/api/data/upload/sales", headers=admin_h,
                       files={"file": ("x.pdf", b"%PDF", "application/pdf")}).status_code == 400


def test_targets_upload_and_crud(client, admin_h, manager_h):
    csv = _csv([{"Month": "2026-01", "Salesperson": "New Person", "Target": 1000},
                {"Month": "2026-01", "Salesperson": "Nobody", "Target": 1000}])
    r = client.post("/api/data/upload/targets", headers=admin_h, files={"file": ("t.csv", csv, "text/csv")}).json()
    assert r["rows_imported"] == 1 and r["rows_rejected"] == 1
    t = client.get("/api/reports", params={"type": "target_salesperson", "salesperson": "New Person",
                                           "period": "2026-01"}, headers=admin_h).json()
    row = t["result"]["rows"][0]
    assert row["target"] == 1000 and row["actual"] == 300 and row["achievement_pct"] == 30.0
    sp = next(s for s in client.get("/api/salespeople", headers=admin_h).json() if s["name"] == "New Person")
    assert client.put("/api/targets", headers=admin_h,
                      json={"month": "2026-01", "amount": 600, "salesperson_id": sp["id"]}).status_code == 200
    t = client.get("/api/reports", params={"type": "target_salesperson", "salesperson": "New Person",
                                           "period": "2026-01"}, headers=admin_h).json()
    assert t["result"]["rows"][0]["achievement_pct"] == 50.0
    assert client.put("/api/targets", headers=manager_h,
                      json={"month": "2026-01", "amount": 1, "salesperson_id": sp["id"]}).status_code == 403


def test_user_management(client, admin_h):
    teams = client.get("/api/teams", headers=admin_h).json()
    sylhet = next(t for t in teams if t["name"] == "Sylhet")
    r = client.post("/api/users", headers=admin_h, json={"email": "m.sylhet@company.com", "full_name": "Sylhet Mgr",
                                                         "role": "manager", "team_id": sylhet["id"],
                                                         "password": "Passw0rd!"})
    assert r.status_code == 200, r.text
    assert client.post("/api/users", headers=admin_h, json={"email": "x@company.com", "full_name": "X",
                                                            "role": "manager", "password": "Passw0rd!"}).status_code == 400
    assert client.post("/api/users", headers=admin_h, json={"email": "y@company.com", "full_name": "Y",
                                                            "role": "admin", "password": "short"}).status_code == 400
    h = login(client, "m.sylhet@company.com", "Passw0rd!")
    perf = client.get("/api/performance", headers=h).json()
    assert {r["name"] for r in perf["teams"]["rows"]} == {"Sylhet"}
    uid = r.json()["id"]
    client.delete(f"/api/users/{uid}", headers=admin_h)
    assert client.post("/api/auth/login", json={"email": "m.sylhet@company.com", "password": "Passw0rd!"}).status_code == 403


def test_upload_with_salesperson_email_only(client, admin_h):
    rows = [
        {"date": "2026-02-03", "order_id": "EM-1", "salesperson_email": "laila.noor@demo.com",
         "customer": "Email Client", "product": "Widget", "quantity": 2, "amount": 500},
        {"date": "2026-02-04", "order_id": "EM-2", "salesperson_email": "laila.noor@demo.com",
         "customer": "Email Client", "product": "Widget", "quantity": 1, "amount": 250.5},
    ]
    body = client.post("/api/data/upload/sales", files={"file": ("e.csv", _csv(rows), "text/csv")},
                       headers=admin_h).json()
    assert body["rows_imported"] == 2 and body["rows_rejected"] == 0, body
    assert body["created"]["salespeople"] == ["Laila Noor"]
    rep = client.get("/api/reports", params={"type": "summary", "salesperson": "Laila Noor",
                                             "start_date": "2026-02-01", "end_date": "2026-02-28"},
                     headers=admin_h).json()
    assert rep["result"]["metrics"]["revenue"] == 750.5
