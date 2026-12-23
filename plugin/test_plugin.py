"""End-to-end test: stub octop_harness, register plugin tools, drive a real
octop-spaces server (temp data dir, port 8766) through the plugin only."""
import asyncio, json, os, subprocess, sys, tempfile, time, types, urllib.request

BASE = "http://127.0.0.1:8766"
PROJ = os.path.expanduser("~/workspace/projects/octop-spaces")
PLUGIN = os.path.expanduser("~/workspace/proactivity/octop-spaces-plugin/octop-spaces-tools")

tmp = tempfile.mkdtemp(prefix="octop-spaces-test-")
env = {**os.environ, "OCTOP_SPACES_DATA": tmp, "OCTOP_SPACES_PORT": "8766",
       "OCTOP_SPACES_ADMIN_PASSWORD": "test-admin-pw-123",
       "OCTOP_SPACES_SECRET": "test-secret-xyz", "PYTHONPATH": f"{PROJ}/server"}
srv = subprocess.Popen([f"{PROJ}/.venv/bin/python", f"{PROJ}/server/run.py"],
                       env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            urllib.request.urlopen(BASE + "/api/health", timeout=2); break
        except Exception:
            time.sleep(0.2)
    def req(method, path, body=None, token=None):
        r = urllib.request.Request(BASE + path, method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json",
                     **({"Authorization": f"Bearer {token}"} if token else {})})
        return json.loads(urllib.request.urlopen(r, timeout=5).read())
    sess = req("POST", "/api/auth/login", {"name": "admin", "password": "test-admin-pw-123"})["token"]
    agent_token = req("POST", "/api/tokens",
        {"name": "weekly-expert", "owner_agent": "weekly-expert",
         "scopes": ["space:write:own", "dashboard:refresh"]}, sess)["token"]
    # dashboard must exist before refresh (owner creates it)
    req("POST", "/api/dashboards", {"slug": "dash", "title": "Dash"}, sess)

    # stub harness with per-tool config like Octop provides
    harness = types.ModuleType("octop_harness"); plugins = types.ModuleType("octop_harness.plugins")
    class PluginContext: pass
    plugins.PluginContext = PluginContext
    plugins.get_tool_config = lambda name: {"base_url": BASE, "token": agent_token}
    harness.plugins = plugins
    sys.modules["octop_harness"] = harness; sys.modules["octop_harness.plugins"] = plugins
    sys.path.insert(0, PLUGIN)
    import main as plugin
    tools = {}
    class Ctx:
        def tool(self, name, fn, description="", config_fields=None):
            assert config_fields and {f["name"] for f in config_fields} == {"base_url", "token"}, name
            tools[name] = fn
    plugin.setup(Ctx())
    assert set(tools) == {"space_create", "space_get", "space_append_entries",
                          "space_upsert_blocks", "space_export", "dashboard_refresh"}, tools.keys()

    async def run():
        out = json.loads(await tools["space_create"]("test-weekly", "测试周报"))
        assert out["slug"] == "test-weekly" and out["visibility"] == "private", out
        entries = json.dumps([{"title": "条目A", "date": "2026-12-23", "category": "官网", "priority": "must",
                               "summary_md": "摘要", "source_url": "https://example.com/a"}], ensure_ascii=False)
        out = json.loads(await tools["space_append_entries"]("test-weekly", entries, "第1期"))
        assert out["added"] == 1, out
        out = json.loads(await tools["space_append_entries"]("test-weekly", entries))
        assert out["added"] == 0 and out["skipped_duplicates"], out  # dedup
        out = json.loads(await tools["space_get"]("test-weekly"))
        assert any(b["type"] == "entry" for b in out["blocks"]), out
        out = json.loads(await tools["space_upsert_blocks"](
            "test-weekly", json.dumps([{"type": "callout", "data": {"text": "结论"}}], ensure_ascii=False)))
        assert out["added"] == 1, out
        html = await tools["space_export"]("test-weekly")
        assert "条目A" in html, html[:200]
        widgets = json.dumps([{"widget_id": "w1", "type": "stat_card", "title": "事项",
                               "as_of": "2026-12-23T19:00:00+08:00", "source": "test",
                               "data": {"value": 3}}], ensure_ascii=False)
        out = json.loads(await tools["dashboard_refresh"]("dash", widgets))
        assert out["ok"] and out["widgets"] == 1, out
        bad = await tools["dashboard_refresh"]("dash", json.dumps(
            [{"widget_id": "w2", "type": "stat_card", "title": "x", "data": {}}]))
        assert "422" in bad, bad  # missing as_of/source rejected
        print("ALL PLUGIN TESTS PASSED: 6 tools registered, create/append/dedup/get/blocks/export/dashboard OK, freshness gate OK")
    asyncio.run(run())
finally:
    srv.terminate()
