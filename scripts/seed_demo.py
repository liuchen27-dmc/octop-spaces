"""Seed demo data: a weekly-report space, a people collection, and a Dash board.
Uses the public REST API exactly like an Octop expert agent would.
Usage: OCTOP_SPACES_BASE=http://127.0.0.1:8765 python scripts/seed_demo.py
"""
import os, json, urllib.request
from datetime import datetime, timezone, timedelta

BASE = os.environ.get("OCTOP_SPACES_BASE", "http://127.0.0.1:8765")

def call(path, method="GET", body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json",
                 **({"Authorization": "Bearer " + token} if token else {})})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())

def main():
    admin_pw = os.environ["OCTOP_SPACES_ADMIN_PASSWORD"]  # required, no default
    tok = call("/api/auth/login", "POST", {"name": "admin", "password": admin_pw})["token"]
    # family member + agent token
    try:
        call("/api/users", "POST", {"name": "family", "password": "family12345", "role": "member"}, tok)
    except Exception:
        pass
    agent = call("/api/tokens", "POST",
                 {"name": "weekly-expert", "owner_agent": "weekly-official",
                  "scopes": ["space:write:own", "dashboard:refresh"]}, tok)["token"]

    # --- weekly report space (agent-created, private by default) ---
    try:
        call("/api/spaces", "POST", {
            "slug": "ai-official-weekly", "title": "三家 AI 官网情报周报", "icon": "📰",
            "description": "Anthropic / OpenAI / Palantir 官方一手情报，按对 AI 工作的帮助筛选",
            "kind": "report", "tags": ["周报", "情报"],
            "blocks": [
                {"type": "stat_row", "data": {"items": [
                    {"label": "本期新增", "value": "5"}, {"label": "必读", "value": "3"},
                    {"label": "累计条目", "value": "62"}]}},
                {"type": "callout", "data": {"tone": "conclusion",
                    "md": "**本期结论**：Agent 工程与评测防错仍是三家共同主线，记忆层独立化信号增强。"}},
                {"type": "heading", "data": {"level": 2, "text": "Agent 工程"}},
            ]}, agent)
    except Exception as e:
        print("space exists or:", e)
    entries = [
        {"title": "Anthropic 发布 Agent 评测与防错实践", "date": "2026-12-20",
         "source_url": "https://www.anthropic.com/news", "source_name": "Anthropic 官网",
         "category": "评测与安全", "priority": "must",
         "summary_md": "官方总结了 Agent 上线前的评测门禁、链路追踪与自动归因做法，强调基于事实判定而非模型自评。",
         "why_md": "直接对应企业 AI 中台右翼高效率防错的观测与评价线。",
         "action_md": "把评测门禁清单映射到数字员工研发流程，做一版试点。", "tags": ["评测", "防错"]},
        {"title": "OpenAI 更新模型与推理能力说明", "date": "2026-12-19",
         "source_url": "https://openai.com/news", "source_name": "OpenAI 官网",
         "category": "模型与推理", "priority": "read",
         "summary_md": "新模型在长上下文与工具调用稳定性上有改进，推理成本分层更细。",
         "why_md": "影响中台模型路由与成本分层设计。",
         "action_md": "更新模型选型对照表，评估日常层是否切换。", "tags": ["大模型"]},
        {"title": "Palantir Ontology 与企业 AI 落地更新", "date": "2026-12-18",
         "source_url": "https://www.palantir.com", "source_name": "Palantir 官网",
         "category": "数据本体企业 AI", "priority": "must",
         "summary_md": "本体层把业务对象、关系与动作统一建模，Agent 在受控动作集内执行。",
         "why_md": "与研产供销服全链路产品问题追踪的本体设计直接相关。",
         "action_md": "选一个追踪场景做本体最小模型验证。", "tags": ["本体", "企业AI"]},
        {"title": "记忆与上下文工程进展汇总", "date": "2026-12-17",
         "source_url": "https://www.anthropic.com/engineering", "source_name": "Anthropic 工程博客",
         "category": "记忆与上下文", "priority": "read",
         "summary_md": "长期记忆从提示词技巧演进为独立架构层：写入晋升、冲突处理与删除墓碑成为标配。",
         "why_md": "支撑 Octop 家庭记忆与企业原生资产积累机制。",
         "action_md": "对照检查 Octop 记忆晋升规则。", "tags": ["记忆"]},
    ]
    r = call("/api/spaces/ai-official-weekly/entries", "POST",
             {"entries": entries, "change_note": "第 2 期增量",
              "stats": [{"label": "本期新增", "value": "4"}, {"label": "必读", "value": "2"},
                        {"label": "累计条目", "value": "66"}]}, agent)
    print("entries:", r)

    # --- people collection ---
    try:
        call("/api/spaces", "POST", {
            "slug": "ai-figures", "title": "硅谷 AI 人物简介", "icon": "👥",
            "description": "35 人跟踪名单 · 层级筛选 · 每月更新", "kind": "collection",
            "tags": ["人物"],
            "blocks": [
                {"type": "card", "data": {"title": "Dario Amodei", "subtitle": "Anthropic CEO",
                    "badges": ["第一层", "Anthropic"],
                    "detail_md": "关注 AI 安全与能力前沿，近期言论聚焦 Agent 可靠性与评测。"}},
                {"type": "card", "data": {"title": "Sam Altman", "subtitle": "OpenAI CEO",
                    "badges": ["第一层", "OpenAI"],
                    "detail_md": "推动常开 personal agent 与应用生态整合。"}},
                {"type": "card", "data": {"title": "Alex Karp", "subtitle": "Palantir CEO",
                    "badges": ["第一层", "Palantir"],
                    "detail_md": "强调本体与主权 AI 在企业和国防场景的落地。"}},
            ]}, agent)
    except Exception as e:
        print("collection exists or:", e)

    # --- Dash board ---
    now = datetime.now(timezone.utc)
    fresh = now.isoformat()
    stale = (now - timedelta(days=3)).isoformat()
    widgets = [
        {"widget_id": "w_attention", "type": "item_list", "title": "需要我处理",
         "as_of": fresh, "source": "agent:main-assistant", "stale_after_minutes": 1440,
         "data": {"items": [
             {"title": "确认周六汇总邮件附件可打开", "detail": "验证跑已发送，待查收确认", "status": "待确认"},
             {"title": "Octop 8 项架构决策拍板", "detail": "模型组合 / 渠道 / 权限粒度等", "status": "待决定"},
             {"title": "Daniela Amodei 是否入跟踪名单", "detail": "2026-12-21 提议，未回复", "status": "待决定"}]}},
        {"widget_id": "w_stats", "type": "stat_card", "title": "本周周报",
         "as_of": fresh, "source": "agent:weekly-official", "stale_after_minutes": 1440,
         "data": {"value": "7 份", "label": "周六 04:00 自动运行 · 09:15 汇总邮件"}},
        {"widget_id": "w_tasks", "type": "status_board", "title": "后台任务",
         "as_of": fresh, "source": "agent:main-assistant", "stale_after_minutes": 720,
         "data": {"groups": [
             {"name": "运行中", "items": [{"title": "octop-spaces 开发与回归测试", "detail": "云端完整部署验证"}]},
             {"name": "已完成", "items": [{"title": "七周报全链路验证", "detail": "邮件已发送"},
                                          {"title": "Dots 迁移文档", "detail": "约 4 万字"}]},
             {"name": "待确认", "items": [{"title": "代理启动器实测", "detail": "登录与图标未验收"}]}]}},
        {"widget_id": "w_health", "type": "health", "title": "系统状态（示例滞后）",
         "as_of": stale, "source": "agent:octop-watch", "stale_after_minutes": 1440,
         "data": {"checks": [
             {"name": "Octop 版本监控", "ok": True, "detail": "b14 安全修复已提醒"},
             {"name": "NAS 备份", "ok": True, "detail": "快照正常"}]}},
    ]
    try:
        call("/api/dashboards", "POST", {"slug": "dash", "title": "Muse Dash", "widgets": widgets}, agent)
    except Exception:
        call("/api/dashboards/dash/refresh", "POST", {"widgets": widgets}, agent)
    print("seed done")

if __name__ == "__main__":
    main()
