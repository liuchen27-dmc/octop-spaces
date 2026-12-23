"""Octop Spaces tools plugin (kind=tool).

Registers six tools that let an Octop expert agent read/write the
octop-spaces sidecar service (spaces + dashboards) over its REST API.

Connection settings are per-agent tool config (Dashboard -> the agent ->
plugins -> this plugin -> each tool's settings), NOT model arguments:
  base_url  e.g. http://192.168.1.10:8765   (NAS LAN address of octop-spaces)
  token     the expert's octop-spaces API token (scope-limited, issued in
            octop-spaces by the owner; never put it in a prompt)

Only the Python standard library is used, so the plugin needs no pip
install on the NAS.
"""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

from octop_harness.plugins import PluginContext, get_tool_config

CONFIG_FIELDS = [
    {"name": "base_url", "type": "text", "required": True},
    {"name": "token", "type": "password", "required": True},
]

_TIMEOUT = 30


def _settings(tool_name: str) -> tuple[str, str]:
    cfg = get_tool_config(tool_name) or {}
    base = str(cfg.get("base_url") or "").strip().rstrip("/")
    token = str(cfg.get("token") or "").strip()
    if not base or not token:
        raise ValueError(
            f"工具 {tool_name} 未配置：请在 Octop 控制台该专家的插件设置里填 "
            "base_url（octop-spaces 的局域网地址，如 http://192.168.1.10:8765）"
            "和 token（octop-spaces 里给该专家发的 API 令牌）。"
        )
    return base, token


def _call_sync(tool_name: str, method: str, path: str, body: dict | None) -> str:
    base, token = _settings(tool_name)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        base + path,
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT) as resp:
            text = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        return f"octop-spaces 返回 {e.code}：{detail}"
    except urllib.error.URLError as e:
        return f"连不上 octop-spaces（{base}）：{e.reason}。先确认 NAS 上服务已启动、base_url 正确。"
    return text[:20000]


async def _call(tool_name: str, method: str, path: str, body: dict | None = None) -> str:
    return await asyncio.to_thread(_call_sync, tool_name, method, path, body)


def _loads(payload_json: str, what: str):
    try:
        return json.loads(payload_json)
    except (TypeError, ValueError):
        raise ValueError(f"{what} 必须是合法 JSON 字符串，收到：{str(payload_json)[:200]}")


async def space_create(slug: str, title: str, description: str = "", kind: str = "report") -> str:
    """Create a new space in octop-spaces. Agent-created spaces start private;
    widening visibility requires the owner's confirmation in the web UI.
    slug: lowercase letters/digits/hyphens. kind: report/collection/dashboard-like kinds."""
    return await _call("space_create", "POST", "/api/spaces", {
        "slug": slug, "title": title, "description": description, "kind": kind,
    })


async def space_get(slug: str) -> str:
    """Read a space's current blocks and entries. ALWAYS call this before
    appending, to check what already exists and avoid duplicate entries."""
    return await _call("space_get", "GET", f"/api/spaces/{slug}")


async def space_append_entries(slug: str, entries_json: str, heading: str = "") -> str:
    """Append weekly-report entries to a space. entries_json is a JSON array;
    each entry MUST have {title, date, source_url, category,
    priority (must/read/skim), summary_md} and should add source_name,
    why_md, action_md, tags. The server dedups by source_url/title
    and reports added vs skipped_duplicates."""
    entries = _loads(entries_json, "entries_json")
    body: dict = {"entries": entries}
    if heading:
        body["heading"] = heading
    return await _call("space_append_entries", "POST", f"/api/spaces/{slug}/entries", body)


async def space_upsert_blocks(slug: str, blocks_json: str, change_note: str = "") -> str:
    """Append content blocks to a space. blocks_json is a JSON array of
    {type, data}; allowed types include heading/paragraph/entry/table/
    stat_row/callout/card. Unknown types are rejected by the server."""
    blocks = _loads(blocks_json, "blocks_json")
    return await _call("space_upsert_blocks", "POST", f"/api/spaces/{slug}/blocks",
                       {"blocks": blocks, "change_note": change_note})


async def space_export(slug: str, fmt: str = "html") -> str:
    """Export a space as a single-file HTML (for email attachments) or
    Markdown (fmt='md'). Returns the exported content (truncated at 20k chars;
    for full files use the web UI export)."""
    fmt = "md" if fmt in ("md", "markdown") else "html"
    return await _call("space_export", "POST", f"/api/spaces/{slug}/export?format={fmt}", {})


async def dashboard_refresh(slug: str, widgets_json: str) -> str:
    """Refresh a dashboard snapshot. widgets_json is a JSON array; each widget
    MUST carry type (stat_card/item_list/status_board/notice/timeline/mini_chart/space_digest/health), title, as_of (data timestamp) and source, plus data.
    Widgets missing as_of/source are rejected — never fake freshness."""
    widgets = _loads(widgets_json, "widgets_json")
    return await _call("dashboard_refresh", "POST", f"/api/dashboards/{slug}/refresh",
                       {"widgets": widgets})


_TOOLS = [
    ("space_create", space_create, "在 octop-spaces 创建空间（默认 private，扩大可见范围须主人确认）"),
    ("space_get", space_get, "读空间现状与已有条目；写入前必须先读回做去重校验"),
    ("space_append_entries", space_append_entries, "向空间增量追加周报条目（服务端按 source_url/标题去重）"),
    ("space_upsert_blocks", space_upsert_blocks, "向空间追加内容块（白名单类型，服务端校验）"),
    ("space_export", space_export, "导出空间为单文件 HTML 或 Markdown"),
    ("dashboard_refresh", dashboard_refresh, "刷新看板快照；每组件必须带 as_of 时点与 source 来源"),
]


def setup(ctx: PluginContext) -> None:
    for name, fn, desc in _TOOLS:
        ctx.tool(name, fn, description=desc, config_fields=CONFIG_FIELDS)
