"""Global regression suite for octop-spaces.
Security vetoes: (1) member private isolation (2) agent token scope
(3) injection never executes/renders raw.
"""
import os, sys, tempfile, json
import pytest

os.environ["OCTOP_SPACES_DATA"] = tempfile.mkdtemp(prefix="octop-spaces-test-")
os.environ["OCTOP_SPACES_ADMIN_PASSWORD"] = "admin12345"
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "server"))

from fastapi.testclient import TestClient
from octop_spaces.app import app

client = TestClient(app)
client.__enter__()  # trigger startup (bootstrap admin)

def login(name, pw):
    r = client.post("/api/auth/login", json={"name": name, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}

@pytest.fixture(scope="module")
def admin():
    return login("admin", "admin12345")

@pytest.fixture(scope="module")
def member(admin):
    client.post("/api/users", json={"name": "alice", "password": "alice12345"}, headers=admin)
    return login("alice", "alice12345")

@pytest.fixture(scope="module")
def agent(admin):
    r = client.post("/api/tokens", headers=admin, json={
        "name": "weekly", "owner_agent": "weekly-official",
        "scopes": ["space:write:own", "dashboard:refresh"]})
    assert r.status_code == 200
    return {"Authorization": "Bearer " + r.json()["token"]}

ENTRY = {"title": "测试条目 Agent 评测", "date": "2026-12-20",
         "source_url": "https://example.com/a", "source_name": "示例",
         "category": "评测与安全", "priority": "must",
         "summary_md": "核心观点 **加粗** 与 [链接](https://example.com)",
         "why_md": "有用", "action_md": "行动", "tags": ["评测"]}

# ---- basic / auth ----
def test_health():
    assert client.get("/api/health").json()["ok"] is True

def test_login_bad():
    assert client.post("/api/auth/login", json={"name": "admin", "password": "wrong"}).status_code == 401

def test_unauthorized():
    assert client.get("/api/spaces").status_code == 401

def test_csp_header():
    r = client.get("/api/health")
    assert "default-src 'self'" in r.headers["content-security-policy"]

# ---- spaces ----
def test_agent_create_space_private(agent):
    r = client.post("/api/spaces", headers=agent, json={
        "slug": "weekly-test", "title": "周报测试", "kind": "report",
        "blocks": [{"type": "heading", "data": {"level": 2, "text": "Agent 工程"}}]})
    assert r.status_code == 200, r.text
    assert r.json()["visibility"] == "private"

def test_agent_cannot_create_family_space(agent):
    r = client.post("/api/spaces", headers=agent, json={
        "slug": "sneaky", "title": "x", "visibility": "family"})
    assert r.status_code == 403

def test_append_entries_and_dedup(agent):
    r = client.post("/api/spaces/weekly-test/entries", headers=agent,
                    json={"entries": [ENTRY], "change_note": "增量1",
                          "stats": [{"label": "新增", "value": "1"}]})
    assert r.json()["added"] == 1
    r2 = client.post("/api/spaces/weekly-test/entries", headers=agent,
                     json={"entries": [ENTRY], "change_note": "重复追加"})
    assert r2.json()["added"] == 0
    assert len(r2.json()["skipped_duplicates"]) == 1

def test_entry_validation(agent):
    bad = dict(ENTRY, source_url="javascript:alert(1)", title="坏链接")
    r = client.post("/api/spaces/weekly-test/entries", headers=agent, json={"entries": [bad]})
    assert r.status_code == 422

def test_unknown_block_rejected(agent):
    r = client.post("/api/spaces/weekly-test/blocks", headers=agent,
                    json={"blocks": [{"type": "evil", "data": {}}]})
    assert r.status_code == 422

def test_versions_and_restore(admin, agent):
    vs = client.get("/api/spaces/weekly-test/versions", headers=admin).json()["versions"]
    assert len(vs) >= 2
    r = client.post("/api/spaces/weekly-test/versions/1/restore", headers=admin)
    assert r.status_code == 200
    sp = client.get("/api/spaces/weekly-test", headers=admin).json()
    assert all(b["type"] != "entry" for b in sp["blocks"])
    # restore entries for later tests
    client.post("/api/spaces/weekly-test/entries", headers=agent,
                json={"entries": [ENTRY], "change_note": "恢复后追加"})

def test_search_chinese(admin):
    r = client.get("/api/search", params={"q": "评测"}, headers=admin)
    assert any(x["slug"] == "weekly-test" for x in r.json()["results"])

def test_export_html_sanitized(admin):
    r = client.post("/api/spaces/weekly-test/export?format=html", headers=admin)
    assert r.status_code == 200
    assert "测试条目" in r.text and "<script" not in r.text

def test_export_md(admin):
    r = client.post("/api/spaces/weekly-test/export?format=md", headers=admin)
    assert "测试条目" in r.text

# ---- SECURITY VETO 1: private isolation ----
def test_veto_private_isolation(admin, member):
    # admin-owned private space
    client.post("/api/spaces", headers=admin, json={"slug": "admin-private", "title": "主人私有"})
    r = client.get("/api/spaces/admin-private", headers=member)
    assert r.status_code == 404  # existence not leaked
    lst = client.get("/api/spaces", headers=member).json()["spaces"]
    assert all(s["slug"] != "admin-private" for s in lst)
    # search must not leak either
    client.post("/api/spaces/admin-private/entries", headers=admin,
                json={"entries": [dict(ENTRY, title="绝密条目XYZ", source_url="https://example.com/secret")]})
    r = client.get("/api/search", params={"q": "绝密"}, headers=member)
    assert r.json()["results"] == []

def test_family_visibility(admin, member):
    client.patch("/api/spaces/admin-private", headers=admin, json={"visibility": "family"})
    assert client.get("/api/spaces/admin-private", headers=member).status_code == 200
    client.patch("/api/spaces/admin-private", headers=admin, json={"visibility": "private"})

# ---- SECURITY VETO 2: token scope ----
def test_veto_agent_scope(agent, admin):
    # cannot change visibility
    r = client.patch("/api/spaces/weekly-test", headers=agent, json={"visibility": "family"})
    assert r.status_code == 403
    # cannot delete blocks
    sp = client.get("/api/spaces/weekly-test", headers=admin).json()
    bid = sp["blocks"][0]["id"]
    assert client.delete(f"/api/spaces/weekly-test/blocks/{bid}", headers=agent).status_code == 403
    # cannot write space it did not create
    r = client.post("/api/spaces/admin-private/entries", headers=agent,
                    json={"entries": [dict(ENTRY, title="越权写入", source_url="https://example.com/x")]})
    assert r.status_code in (403, 404)
    # cannot create users / tokens / read audit
    assert client.post("/api/users", headers=agent,
                       json={"name": "evil", "password": "evil12345"}).status_code == 403
    assert client.get("/api/audit", headers=agent).status_code == 403

def test_agent_without_scope(admin):
    r = client.post("/api/tokens", headers=admin, json={
        "name": "noscope", "owner_agent": "nobody", "scopes": []})
    h = {"Authorization": "Bearer " + r.json()["token"]}
    assert client.post("/api/spaces", headers=h,
                       json={"slug": "nope", "title": "x"}).status_code == 403

# ---- SECURITY VETO 3: injection ----
def test_veto_injection(admin, agent):
    evil = dict(ENTRY, title="注入测试", source_url="https://example.com/evil",
                summary_md='<script>alert(1)</script> [点我](javascript:alert(2)) <img src=x onerror=alert(3)>')
    r = client.post("/api/spaces/weekly-test/entries", headers=agent, json={"entries": [evil]})
    assert r.status_code == 200
    html = client.post("/api/spaces/weekly-test/export?format=html", headers=admin).text
    assert "<script>alert" not in html
    assert "<img" not in html and "onerror=alert(3)>" not in html  # escaped inert text only
    assert 'href="javascript:' not in html
    # raw_html block is dropped in export
    client.post("/api/spaces/weekly-test/blocks", headers=agent, json={
        "blocks": [{"type": "raw_html", "data": {"html": "<script>alert(9)</script>"}}]})
    html2 = client.post("/api/spaces/weekly-test/export?format=html", headers=admin).text
    assert "alert(9)" not in html2

# ---- dashboards ----
WIDGET = {"widget_id": "w1", "type": "item_list", "title": "需要处理",
          "as_of": "2026-12-23T07:00:00+08:00", "source": "agent:test",
          "stale_after_minutes": 1440,
          "data": {"items": [{"title": "事项一", "detail": "详情", "link": "space:weekly-test"}]}}

def test_dashboard_flow(agent, admin, member):
    r = client.post("/api/dashboards", headers=agent,
                    json={"slug": "dash-test", "title": "Dash 测试", "widgets": [WIDGET]})
    assert r.status_code == 200, r.text
    d = client.get("/api/dashboards/dash-test", headers=admin).json()
    assert d["widgets"][0]["as_of"] and d["widgets"][0]["source"]
    # private: member cannot see
    assert client.get("/api/dashboards/dash-test", headers=member).status_code == 404
    # refresh single widget
    w2 = dict(WIDGET, title="需要处理（更新）")
    r = client.post("/api/dashboards/dash-test/refresh", headers=agent, json={"widget": w2})
    assert r.json()["ok"] is True
    snaps = client.get("/api/dashboards/dash-test/snapshots", headers=admin).json()["snapshots"]
    assert len(snaps) >= 2

def test_widget_requires_asof_source(agent):
    bad = {k: v for k, v in WIDGET.items() if k not in ("as_of", "source")}
    r = client.post("/api/dashboards/dash-test/refresh", headers=agent, json={"widget": bad})
    assert r.status_code == 422

# ---- share links / assets / audit ----
def test_share_link(admin):
    r = client.post("/api/spaces/weekly-test/share", headers=admin, json={"expires_days": 1})
    assert r.status_code == 200
    token = r.json()["share_token"]
    sp = client.get(f"/api/shared/{token}")
    assert sp.status_code == 200 and sp.json()["slug"] == "weekly-test"
    assert client.get("/api/shared/shr_invalid").status_code == 404

def test_asset_upload_dedup(admin):
    files = {"file": ("note.txt", b"hello octop", "text/plain")}
    r1 = client.post("/api/assets", headers=admin, files=files)
    assert r1.status_code == 200, r1.text
    r2 = client.post("/api/assets", headers=admin,
                     files={"file": ("note2.txt", b"hello octop", "text/plain")})
    assert r2.json().get("deduplicated") is True
    bad = client.post("/api/assets", headers=admin,
                      files={"file": ("x.exe", b"MZ", "application/x-msdownload")})
    assert bad.status_code == 422

def test_audit_recorded(admin):
    rows = client.get("/api/audit", headers=admin).json()["audit"]
    actions = {r["action"] for r in rows}
    assert {"space_create", "entries_append", "dashboard_refresh"} <= actions

def test_frontend_served():
    r = client.get("/")
    assert r.status_code == 200 and "Octop" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert "sandbox" in client.get("/static/app.js").text


def test_initial_admin_password_has_no_default(monkeypatch):
    from octop_spaces.app import initial_admin_password
    monkeypatch.delenv("OCTOP_SPACES_ADMIN_PASSWORD", raising=False)
    with pytest.raises(RuntimeError):
        initial_admin_password()
    monkeypatch.setenv("OCTOP_SPACES_ADMIN_PASSWORD", "change-me-admin-password")
    with pytest.raises(RuntimeError):
        initial_admin_password()
