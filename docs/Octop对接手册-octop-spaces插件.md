# Octop 对接手册：octop-spaces 工具插件

> 2026-12-23 晚补齐。下午的解释里留了一句不确定——「工具注册方式取决于你的 Octop 版本」。
> 我查了你 NAS 上同版的 Octop v1.0.3b12 源码，结论明确：**b12 原生支持工具插件**
> （`docs/plugin-package.md`：ZIP 安装、`plugin.yaml` + `setup(ctx)` + `ctx.tool(...)`，
> 每专家独立配置），不需要脚本封装，也不需要改 Octop 核心。
> 插件已按这个规范写好并实测，本文是照着做就能连通的步骤。

## 形态（一句话）

```
Octop 主服务（NAS）                     octop-spaces（NAS 另一容器 :8765）
专家智能体 ── 工具插件(6个工具) ──HTTP+令牌──▶ 空间/看板后端+页面
```

插件就是专家手里的遥控器：专家调用 `space_append_entries`，插件带着该专家的
令牌去调 octop-spaces 的 REST API。令牌和地址存在 Octop 的工具配置里，
**不进提示词、不进模型上下文**。

## 交付物

- `octop-spaces-tools-0.1.0.zip`：插件包（`plugin.yaml` + `main.py`，纯标准库，
  NAS 上无需 pip 装依赖）
- 6 个工具：`space_create` / `space_get` / `space_append_entries` /
  `space_upsert_blocks` / `space_export` / `dashboard_refresh`
- 每个工具的配置项相同：`base_url`（octop-spaces 局域网地址）、
  `token`（该专家的 API 令牌，密码字段）

## 连通步骤（约 10 分钟）

### 1. NAS 上起 octop-spaces

按仓库《编译打包部署文档》：改 compose 里的 `OCTOP_SPACES_SECRET` 与
`OCTOP_SPACES_ADMIN_PASSWORD`（占位值会拒绝启动，这是下午加固的），
`docker compose up -d --build`，浏览器打开 `http://<NAS局域网IP>:8765` 能登录即成功。
只绑局域网，不要做公网端口映射。

### 2. 给每个专家发令牌

⚠️ 如实标注一个缺口：**octop-spaces 前端还没有发令牌的界面**，目前只能用 API 发。
在能访问 NAS 的机器上执行（把地址、密码换成你的）：

```bash
# 登录拿会话
SESS=$(curl -s -X POST http://<NAS-IP>:8765/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"name":"admin","password":"<管理员密码>"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')

# 给周报专家发令牌（scope 只给需要的）
curl -s -X POST http://<NAS-IP>:8765/api/tokens \
  -H "Authorization: Bearer $SESS" -H 'Content-Type: application/json' \
  -d '{"name":"weekly-expert","owner_agent":"weekly-expert","scopes":["space:write:own","dashboard:refresh"]}'
```

返回的 `token`（`oct_...`）只显示这一次，存好。每个专家一把、scope 最小化：
只写周报的专家不给 `dashboard:refresh`，只刷看板的不给 `space:write:own`。
令牌管理界面可以列为下一版小功能，你点头我补上并推 GitHub。

### 3. 在 Octop 里装插件

Octop 控制台 → 插件管理 → 上传 ZIP（选 `octop-spaces-tools-0.1.0.zip`）。
装好后到目标专家 → 插件 → 启用「Octop Spaces 工具」，
逐个工具点设置，填 `base_url=http://<NAS-IP>:8765`、`token=<第2步的令牌>`，
并确认 6 个工具开关都开着（不需要的工具可以关掉，比如只读专家只开 `space_get`）。

### 4. 验证连通（对专家说三句话）

1. 「用 space_create 建一个 slug 为 test-weekly、标题测试周报的空间」
   → 应返回空间信息，可见范围 private。
2. 「用 space_append_entries 给 test-weekly 加一条测试条目」
   （条目必填 title/date/source_url/category/priority/summary_md）
   → 返回 added:1；再发一次同样的 → added:0、skipped_duplicates 有内容（去重生效）。
3. 浏览器打开 octop-spaces 页面，test-weekly 里能看到那条条目 → 全链路通。

看板同理：先在 octop-spaces 里建好 dashboard（或让专家用 API 建），
专家用 `dashboard_refresh` 刷新，每组件必须带 `as_of` 时点和 `source` 来源，
缺了会被服务端 422 拒绝——这是防假装实时的硬门禁。

## 已实测 / 未实测

- ✅ 已实测（今晚，云端）：按 b12 插件规范用桩 harness 注册 6 个工具，
  对真实启动的 octop-spaces 服务全流程跑通——建空间（private）、追加条目、
  重复追加被去重、读回、追加块、导出 HTML 含条目、看板刷新、
  缺 as_of/source 被 422 拒绝。
- ⚠️ 未实测：插件在你 NAS 的 Octop b12 里实际安装加载（云端没有你的 Octop 实例；
  规范依据是 b12 源码 `docs/plugin-package.md` 与官方 `plugins/demo-toolkit` 示例，
  写法与示例一致）。第 4 步验证就是为这一步准备的，装不上把报错发我。

## 仍然不对接的部分（与下午说法一致）

账号不互通（两套登录）、界面不嵌入（独立网页靠链接跳转）、
记忆不互通（空间内容不会自动进 Octop 记忆）。这三项是旁路路线的已知代价，
等 Octop 稳定或你确认块模型合用，再谈插件化界面 / SSO / 记忆打通。
