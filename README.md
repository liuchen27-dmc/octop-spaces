# octop-spaces

为 Octop（家庭 NAS 自托管多 Agent 平台）补齐的**空间（Spaces）与看板（Dashboard）**旁路服务。
不改 Octop 核心：独立容器运行，Octop 专家智能体通过 REST API 写入，主人与家庭成员用浏览器阅读。

- 后端：FastAPI + SQLite（WAL）+ FTS5 中文 bigram 搜索
- 前端：轻量 SPA（原生 JS，零构建），块白名单渲染、Markdown 消毒、raw_html 沙箱 iframe
- 权限：private 默认、多成员可见范围、Agent 令牌 scope、审计日志、只读分享链接
- 看板：每组件强制 as_of 时点 + source 来源，滞后标黄，不假装实时

## 快速开始（Docker）

```bash
# 1. 修改 docker-compose.yml 中的 SECRET 与管理员密码
# 2. 启动
docker compose up -d --build
# 3. 打开 http://<NAS局域网IP>:8765 登录
# 4. （可选）灌入演示数据
OCTOP_SPACES_ADMIN_PASSWORD=<管理员密码> OCTOP_SPACES_BASE=http://127.0.0.1:8765 python3 scripts/seed_demo.py
```

## 本地开发

```bash
python3 -m venv .venv && .venv/bin/pip install -r server/requirements.txt pytest httpx
OCTOP_SPACES_DATA=$PWD/data PYTHONPATH=$PWD/server .venv/bin/python server/run.py
.venv/bin/python -m pytest tests/ -q   # 全局回归（含安全三项一票否决）
```

## 文档

- `docs/代码推送说明.md` — 仓库结构、提交规范、推送前检查、PR 模板
- `docs/编译打包部署文档.md` — 构建、Docker、NAS 部署、备份恢复、升级回滚、安全收紧
- `docs/测试报告.md` — 全局回归与云端部署验证结果、截图说明
- 设计方案：《Octop空间与看板-功能架构与开发方案》（2026-12-23）

## 与 Octop 上游的关系

基于 TencentCloud/Octop v1.0.3b12（commit b734aac，MIT）源码分析集成点后独立开发；
本仓库不包含 Octop 上游代码（`upstream/` 仅本地参照，已 gitignore）。
专家工具定义见 `integration/octop-tools.json`。
