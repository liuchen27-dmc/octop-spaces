import json, os, re, hashlib, secrets
from datetime import datetime, timezone, timedelta
from typing import Any, Optional

from fastapi import FastAPI, Request, HTTPException, UploadFile, File
from fastapi.responses import JSONResponse, HTMLResponse, FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator

from . import db
from .security import (hash_password, verify_password, make_session, parse_session,
                       hash_token, new_id, md_to_html, sanitize_html, bigrams, valid_url)

app = FastAPI(title="octop-spaces", version="0.1.0")

BLOCK_TYPES = {"heading","paragraph","entry","table","stat_row","callout","divider",
               "toc","card","chart","timeline","attachment","quote","raw_html"}
WIDGET_TYPES = {"stat_card","item_list","status_board","notice","timeline",
                "mini_chart","space_digest","health"}
VISIBILITIES = {"private","members","family","link"}

def now():
    return datetime.now(timezone.utc).isoformat()

@app.middleware("http")
async def security_headers(request, call_next):
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: https:; frame-src 'self' data:; object-src 'none'; base-uri 'self'")
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    return resp

# ---------- auth ----------
class Actor:
    def __init__(self, kind, user=None, agent=None, scopes=None):
        self.kind = kind            # 'user' | 'agent'
        self.user = user            # dict row
        self.agent = agent          # agent name
        self.scopes = scopes or []
    @property
    def label(self):
        return f"user:{self.user['name']}" if self.kind == "user" else f"agent:{self.agent}"
    @property
    def user_id(self):
        return self.user["id"] if self.user else None
    def has_scope(self, scope):
        return self.kind == "user" or scope in self.scopes or "*" in self.scopes

def get_actor(request: Request) -> Actor:
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.cookies.get("session", "")
    if not token:
        raise HTTPException(401, "unauthorized")
    c = db.conn()
    if token.startswith("oct_"):  # agent api token
        row = c.execute("SELECT * FROM api_tokens WHERE token_hash=? AND revoked=0",
                        (hash_token(token),)).fetchone()
        if not row:
            raise HTTPException(401, "invalid token")
        if row["expires_at"] and row["expires_at"] < now():
            raise HTTPException(401, "token expired")
        owner = None
        if row["owner_user_id"]:
            u = c.execute("SELECT * FROM users WHERE id=?", (row["owner_user_id"],)).fetchone()
            owner = dict(u) if u else None
        return Actor("agent", user=owner, agent=row["owner_agent"],
                     scopes=json.loads(row["scopes_json"]))
    uid = parse_session(token)
    if not uid:
        raise HTTPException(401, "invalid session")
    u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    if not u:
        raise HTTPException(401, "unknown user")
    return Actor("user", user=dict(u))

def audit(actor_label, action, target, detail=None, ip=None):
    db.conn().execute(
        "INSERT INTO audit_log(actor,action,target,detail_json,ip,created_at) VALUES(?,?,?,?,?,?)",
        (actor_label, action, target, json.dumps(detail or {}, ensure_ascii=False), ip, now()))
    db.conn().commit()

_PLACEHOLDER_ADMIN_PASSWORDS = {"", "change-me-admin-password"}

def initial_admin_password():
    pw = os.environ.get("OCTOP_SPACES_ADMIN_PASSWORD", "")
    if pw in _PLACEHOLDER_ADMIN_PASSWORDS:
        raise RuntimeError(
            "OCTOP_SPACES_ADMIN_PASSWORD must be set to a non-placeholder "
            "password before first startup")
    return pw

def bootstrap_admin():
    c = db.conn()
    if c.execute("SELECT COUNT(*) n FROM users").fetchone()["n"] == 0:
        name = os.environ.get("OCTOP_SPACES_ADMIN", "admin")
        pw = initial_admin_password()
        c.execute("INSERT INTO users(id,name,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                  (new_id("user_"), name, hash_password(pw), "admin", now()))
        c.commit()

@app.on_event("startup")
def _startup():
    db.conn(); bootstrap_admin()

@app.get("/api/health")
def health():
    return {"ok": True, "service": "octop-spaces", "time": now()}

class LoginIn(BaseModel):
    name: str; password: str

@app.post("/api/auth/login")
def login(body: LoginIn, request: Request):
    c = db.conn()
    u = c.execute("SELECT * FROM users WHERE name=?", (body.name,)).fetchone()
    if not u or not verify_password(body.password, u["password_hash"] or ""):
        audit(f"user:{body.name}", "login_failed", "auth", ip=request.client.host)
        raise HTTPException(401, "bad credentials")
    token = make_session(u["id"])
    audit(f"user:{u['name']}", "login", "auth", ip=request.client.host)
    resp = JSONResponse({"token": token, "user": {"id": u["id"], "name": u["name"], "role": u["role"]}})
    resp.set_cookie("session", token, httponly=True, samesite="lax", max_age=7*24*3600)
    return resp

@app.get("/api/auth/me")
def me(request: Request):
    a = get_actor(request)
    return {"kind": a.kind, "label": a.label, "scopes": a.scopes,
            "user": ({"id": a.user["id"], "name": a.user["name"], "role": a.user["role"]} if a.user else None)}

class UserIn(BaseModel):
    name: str; password: str; role: str = "member"

@app.post("/api/users")
def create_user(body: UserIn, request: Request):
    a = get_actor(request)
    if a.kind != "user" or a.user["role"] != "admin":
        raise HTTPException(403, "admin only")
    if body.role not in ("admin", "member"):
        raise HTTPException(422, "bad role")
    c = db.conn()
    uid = new_id("user_")
    try:
        c.execute("INSERT INTO users(id,name,password_hash,role,created_at) VALUES(?,?,?,?,?)",
                  (uid, body.name, hash_password(body.password), body.role, now()))
        c.commit()
    except Exception:
        raise HTTPException(409, "user exists")
    audit(a.label, "user_create", body.name)
    return {"id": uid, "name": body.name, "role": body.role}

@app.get("/api/users")
def list_users(request: Request):
    a = get_actor(request)
    if a.kind != "user":
        raise HTTPException(403, "user only")
    rows = db.conn().execute("SELECT id,name,role,created_at FROM users ORDER BY created_at").fetchall()
    return {"users": [dict(r) for r in rows]}

class TokenIn(BaseModel):
    name: str; owner_agent: str; scopes: list[str]; expires_days: Optional[int] = None

@app.post("/api/tokens")
def create_token(body: TokenIn, request: Request):
    a = get_actor(request)
    if a.kind != "user" or a.user["role"] != "admin":
        raise HTTPException(403, "admin only")
    raw = "oct_" + secrets.token_hex(24)
    exp = (datetime.now(timezone.utc) + timedelta(days=body.expires_days)).isoformat() if body.expires_days else None
    db.conn().execute(
        "INSERT INTO api_tokens(id,name,token_hash,scopes_json,owner_agent,owner_user_id,expires_at,created_at)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (new_id("tok_"), body.name, hash_token(raw), json.dumps(body.scopes),
         body.owner_agent, a.user["id"], exp, now()))
    db.conn().commit()
    audit(a.label, "token_create", body.owner_agent, {"scopes": body.scopes})
    return {"token": raw, "scopes": body.scopes, "expires_at": exp}

@app.get("/api/audit")
def audit_list(request: Request, limit: int = 100):
    a = get_actor(request)
    if a.kind != "user" or a.user["role"] != "admin":
        raise HTTPException(403, "admin only")
    rows = db.conn().execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?",
                             (min(limit, 500),)).fetchall()
    return {"audit": [dict(r) for r in rows]}

# ---------- spaces ----------
def space_row(slug):
    return db.conn().execute("SELECT * FROM spaces WHERE slug=?", (slug,)).fetchone()

def can_read_space(actor: Actor, sp) -> bool:
    if actor.kind == "user" and actor.user["role"] == "admin":
        return True
    if actor.user_id and sp["owner_id"] == actor.user_id:
        return True
    if sp["visibility"] == "family" and actor.user_id:
        return True
    if sp["visibility"] == "members" and actor.user_id:
        r = db.conn().execute("SELECT 1 FROM space_members WHERE space_id=? AND user_id=?",
                              (sp["id"], actor.user_id)).fetchone()
        return bool(r)
    return False

def can_write_space(actor: Actor, sp) -> bool:
    if actor.kind == "agent":
        if not actor.has_scope("space:write:own"):
            return False
        # agent may only write spaces it created, owned by its owner user
        return sp["created_by"] == actor.label and sp["owner_id"] == actor.user_id
    if actor.user["role"] == "admin" or sp["owner_id"] == actor.user_id:
        return True
    r = db.conn().execute(
        "SELECT 1 FROM space_members WHERE space_id=? AND user_id=? AND permission='write'",
        (sp["id"], actor.user_id)).fetchone()
    return bool(r)

def get_space_or_404(actor, slug, write=False):
    sp = space_row(slug)
    if not sp or not can_read_space(actor, sp):
        raise HTTPException(404, "space not found")
    if write and not can_write_space(actor, sp):
        audit(actor.label, "space_write_denied", slug)
        raise HTTPException(403, "no write permission")
    return sp

def validate_block(b: dict) -> dict:
    t = b.get("type")
    if t not in BLOCK_TYPES:
        raise HTTPException(422, f"unknown block type: {t}")
    data = b.get("data") or {}
    if t == "entry":
        for f in ("title", "date", "source_url", "category", "priority", "summary_md"):
            if not data.get(f):
                raise HTTPException(422, f"entry missing {f}")
        if data["priority"] not in ("must", "read", "skim"):
            raise HTTPException(422, "bad priority")
        if not valid_url(data["source_url"]):
            raise HTTPException(422, "source_url must be http/https")
    if t == "heading" and not data.get("text"):
        raise HTTPException(422, "heading missing text")
    if t == "card" and not data.get("title"):
        raise HTTPException(422, "card missing title")
    return {"id": b.get("id") or new_id("blk_"), "type": t, "data": data}

def current_blocks(space_id):
    rows = db.conn().execute(
        "SELECT * FROM blocks WHERE space_id=? ORDER BY position", (space_id,)).fetchall()
    return [{"id": r["id"], "type": r["type"], "data": json.loads(r["data_json"])} for r in rows]

def block_text(b):
    d = b["data"]
    parts = [str(d.get(k, "")) for k in
             ("title","text","md","summary_md","why_md","action_md","category","subtitle","detail_md")]
    parts += [str(x) for x in d.get("tags", [])]
    return " ".join(p for p in parts if p)

def save_version(actor, sp, blocks, change_note):
    c = db.conn()
    version = sp["current_version"] + 1
    c.execute("DELETE FROM blocks WHERE space_id=?", (sp["id"],))
    c.execute("DELETE FROM blocks_fts WHERE space_id=?", (sp["id"],))
    for i, b in enumerate(blocks):
        d = b["data"]
        c.execute(
            "INSERT INTO blocks(id,space_id,position,type,data_json,category,priority,entry_date,source_url,title,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (b["id"], sp["id"], i, b["type"], json.dumps(d, ensure_ascii=False),
             d.get("category"), d.get("priority"), d.get("date"), d.get("source_url"),
             d.get("title") or d.get("text"), now()))
        c.execute("INSERT INTO blocks_fts(block_id,space_id,content) VALUES(?,?,?)",
                  (b["id"], sp["id"], bigrams(block_text(b))))
    c.execute(
        "INSERT INTO space_versions(id,space_id,version,blocks_json,change_note,created_by,created_at)"
        " VALUES(?,?,?,?,?,?,?)",
        (new_id("ver_"), sp["id"], version, json.dumps(blocks, ensure_ascii=False),
         change_note or "", actor.label, now()))
    c.execute("UPDATE spaces SET current_version=?, updated_at=? WHERE id=?",
              (version, now(), sp["id"]))
    c.commit()
    return version

def space_public(sp, blocks=None):
    out = {k: sp[k] for k in ("id","slug","title","description","kind","owner_id","visibility",
                              "icon","color","current_version","pinned","archived",
                              "created_by","created_at","updated_at")}
    out["tags"] = json.loads(sp["tags_json"] or "[]")
    out["settings"] = json.loads(sp["settings_json"] or "{}")
    if blocks is not None:
        out["blocks"] = blocks
    return out

class SpaceIn(BaseModel):
    slug: str; title: str; description: str = ""; kind: str = "report"
    icon: str = ""; color: str = ""; tags: list[str] = []
    visibility: str = "private"; blocks: list[dict] = []; change_note: str = "创建空间"
    @field_validator("slug")
    @classmethod
    def _slug(cls, v):
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,63}", v):
            raise ValueError("slug must be lowercase letters/digits/hyphens")
        return v

@app.post("/api/spaces")
def create_space(body: SpaceIn, request: Request):
    a = get_actor(request)
    if a.kind == "agent" and not a.has_scope("space:write:own"):
        raise HTTPException(403, "missing scope space:write:own")
    if not a.user_id:
        raise HTTPException(403, "agent token has no owner user")
    if body.visibility not in VISIBILITIES:
        raise HTTPException(422, "bad visibility")
    if a.kind == "agent" and body.visibility != "private":
        raise HTTPException(403, "agent-created spaces must start private")
    if space_row(body.slug):
        raise HTTPException(409, "slug exists")
    c = db.conn(); sid = new_id("sp_")
    c.execute(
        "INSERT INTO spaces(id,slug,title,description,kind,owner_id,visibility,icon,color,tags_json,"
        "created_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (sid, body.slug, body.title, body.description, body.kind, a.user_id, body.visibility,
         body.icon, body.color, json.dumps(body.tags, ensure_ascii=False), a.label, now(), now()))
    c.commit()
    blocks = [validate_block(b) for b in body.blocks]
    sp = space_row(body.slug)
    version = save_version(a, sp, blocks, body.change_note)
    audit(a.label, "space_create", body.slug, {"kind": body.kind})
    return space_public(space_row(body.slug), blocks) | {"version": version}

@app.get("/api/spaces")
def list_spaces(request: Request):
    a = get_actor(request)
    rows = db.conn().execute("SELECT * FROM spaces WHERE archived=0 ORDER BY pinned DESC, updated_at DESC").fetchall()
    return {"spaces": [space_public(r) for r in rows if can_read_space(a, r)]}

@app.get("/api/spaces/{slug}")
def get_space(slug: str, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug)
    return space_public(sp, current_blocks(sp["id"]))

class SpacePatch(BaseModel):
    title: Optional[str] = None; description: Optional[str] = None
    visibility: Optional[str] = None; icon: Optional[str] = None
    color: Optional[str] = None; tags: Optional[list[str]] = None
    pinned: Optional[bool] = None; archived: Optional[bool] = None

@app.patch("/api/spaces/{slug}")
def patch_space(slug: str, body: SpacePatch, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    if body.visibility is not None:
        if body.visibility not in VISIBILITIES:
            raise HTTPException(422, "bad visibility")
        if a.kind == "agent":
            audit(a.label, "visibility_change_denied", slug)
            raise HTTPException(403, "visibility change requires owner confirmation")
    sets, vals = [], []
    for f in ("title","description","visibility","icon","color"):
        v = getattr(body, f)
        if v is not None:
            sets.append(f"{f}=?"); vals.append(v)
    if body.tags is not None:
        sets.append("tags_json=?"); vals.append(json.dumps(body.tags, ensure_ascii=False))
    if body.pinned is not None:
        sets.append("pinned=?"); vals.append(1 if body.pinned else 0)
    if body.archived is not None:
        if a.kind == "agent":
            raise HTTPException(403, "archive requires owner")
        sets.append("archived=?"); vals.append(1 if body.archived else 0)
    if sets:
        sets.append("updated_at=?"); vals.append(now()); vals.append(sp["id"])
        db.conn().execute(f"UPDATE spaces SET {','.join(sets)} WHERE id=?", vals)
        db.conn().commit()
    audit(a.label, "space_patch", slug, body.model_dump(exclude_none=True))
    return space_public(space_row(slug))

class MembersIn(BaseModel):
    user_id: str; permission: str = "read"

@app.post("/api/spaces/{slug}/members")
def add_member(slug: str, body: MembersIn, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug)
    if a.kind != "user" or not (a.user["role"] == "admin" or sp["owner_id"] == a.user_id):
        raise HTTPException(403, "owner only")
    db.conn().execute(
        "INSERT OR REPLACE INTO space_members(space_id,user_id,permission) VALUES(?,?,?)",
        (sp["id"], body.user_id, body.permission))
    db.conn().commit()
    audit(a.label, "space_member_add", slug, {"user_id": body.user_id})
    return {"ok": True}

class BlocksIn(BaseModel):
    blocks: list[dict]; change_note: str = ""; position: Optional[int] = None

@app.post("/api/spaces/{slug}/blocks")
def append_blocks(slug: str, body: BlocksIn, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    blocks = current_blocks(sp["id"])
    new_blocks = [validate_block(b) for b in body.blocks]
    if body.position is None:
        blocks = blocks + new_blocks
    else:
        blocks = blocks[:body.position] + new_blocks + blocks[body.position:]
    version = save_version(a, sp, blocks, body.change_note)
    audit(a.label, "blocks_append", slug, {"count": len(new_blocks)})
    return {"version": version, "added": len(new_blocks)}

class EntriesIn(BaseModel):
    entries: list[dict]; stats: Optional[list[dict]] = None
    change_note: str = ""; heading: Optional[str] = None

@app.post("/api/spaces/{slug}/entries")
def append_entries(slug: str, body: EntriesIn, request: Request):
    """Weekly-report incremental append with dedup by source_url/title."""
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    blocks = current_blocks(sp["id"])
    seen_urls = {b["data"].get("source_url") for b in blocks if b["type"] == "entry"}
    seen_titles = {(b["data"].get("title") or "").strip().lower() for b in blocks if b["type"] == "entry"}
    added, skipped = [], []
    for e in body.entries:
        key_t = (e.get("title") or "").strip().lower()
        if e.get("source_url") in seen_urls or key_t in seen_titles:
            skipped.append(e.get("title")); continue
        added.append(validate_block({"type": "entry", "data": e}))
        seen_urls.add(e.get("source_url")); seen_titles.add(key_t)
    if body.heading and added:
        blocks.append(validate_block({"type": "heading",
                                      "data": {"level": 2, "text": body.heading}}))
    blocks = blocks + added
    if body.stats:
        stat = validate_block({"type": "stat_row", "data": {"items": body.stats}})
        idx = next((i for i, b in enumerate(blocks) if b["type"] == "stat_row"), None)
        if idx is None:
            blocks.insert(0, stat)
        else:
            stat["id"] = blocks[idx]["id"]; blocks[idx] = stat
    version = save_version(a, sp, blocks, body.change_note)
    audit(a.label, "entries_append", slug, {"added": len(added), "skipped": len(skipped)})
    return {"version": version, "added": len(added), "skipped_duplicates": skipped}

@app.patch("/api/spaces/{slug}/blocks/{block_id}")
def patch_block(slug: str, block_id: str, body: dict, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    blocks = current_blocks(sp["id"])
    for i, b in enumerate(blocks):
        if b["id"] == block_id:
            blocks[i] = validate_block({"id": block_id, "type": body.get("type", b["type"]),
                                        "data": body.get("data", b["data"])})
            version = save_version(a, sp, blocks, body.get("change_note", "更新块"))
            audit(a.label, "block_patch", slug, {"block_id": block_id})
            return {"version": version}
    raise HTTPException(404, "block not found")

@app.delete("/api/spaces/{slug}/blocks/{block_id}")
def delete_block(slug: str, block_id: str, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    if a.kind == "agent":
        audit(a.label, "block_delete_denied", slug)
        raise HTTPException(403, "block deletion requires owner confirmation")
    blocks = [b for b in current_blocks(sp["id"]) if b["id"] != block_id]
    version = save_version(a, sp, blocks, "删除块")
    audit(a.label, "block_delete", slug, {"block_id": block_id})
    return {"version": version}

@app.get("/api/spaces/{slug}/versions")
def list_versions(slug: str, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug)
    rows = db.conn().execute(
        "SELECT version,change_note,created_by,created_at FROM space_versions "
        "WHERE space_id=? ORDER BY version DESC", (sp["id"],)).fetchall()
    return {"versions": [dict(r) for r in rows]}

@app.post("/api/spaces/{slug}/versions/{version}/restore")
def restore_version(slug: str, version: int, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug, write=True)
    if a.kind == "agent":
        raise HTTPException(403, "restore requires owner")
    row = db.conn().execute(
        "SELECT blocks_json FROM space_versions WHERE space_id=? AND version=?",
        (sp["id"], version)).fetchone()
    if not row:
        raise HTTPException(404, "version not found")
    blocks = json.loads(row["blocks_json"])
    new_version = save_version(a, sp, blocks, f"回滚到版本 {version}")
    audit(a.label, "space_restore", slug, {"from_version": version})
    return {"version": new_version}

@app.get("/api/search")
def search(request: Request, q: str, space: Optional[str] = None):
    a = get_actor(request)
    query = bigrams(q)
    if not query:
        return {"results": []}
    fts_q = " OR ".join(f'"{t}"' for t in query.split())
    rows = db.conn().execute(
        "SELECT f.block_id, f.space_id, s.slug, s.title AS space_title, b.type, b.title, b.category, b.priority "
        "FROM blocks_fts f JOIN spaces s ON s.id=f.space_id JOIN blocks b ON b.id=f.block_id "
        "WHERE blocks_fts MATCH ? LIMIT 100", (fts_q,)).fetchall()
    results = []
    for r in rows:
        sp = db.conn().execute("SELECT * FROM spaces WHERE id=?", (r["space_id"],)).fetchone()
        if space and r["slug"] != space:
            continue
        if sp and can_read_space(a, sp):
            results.append(dict(r))
    return {"results": results}

# ---------- dashboards ----------
def dash_row(slug):
    return db.conn().execute("SELECT * FROM dashboards WHERE slug=?", (slug,)).fetchone()

def can_read_dash(actor, d) -> bool:
    if actor.kind == "user" and actor.user["role"] == "admin":
        return True
    if actor.user_id and d["owner_id"] == actor.user_id:
        return True
    if d["visibility"] == "family" and actor.user_id:
        return True
    if d["visibility"] == "members" and actor.user_id:
        return bool(db.conn().execute(
            "SELECT 1 FROM dashboard_members WHERE dashboard_id=? AND user_id=?",
            (d["id"], actor.user_id)).fetchone())
    return False

def validate_widget(w: dict) -> dict:
    if w.get("type") not in WIDGET_TYPES:
        raise HTTPException(422, f"unknown widget type: {w.get('type')}")
    if not w.get("as_of") or not w.get("source"):
        raise HTTPException(422, "widget must carry as_of and source")
    return {"widget_id": w.get("widget_id") or new_id("w_"), "type": w["type"],
            "title": w.get("title", ""), "as_of": w["as_of"], "source": w["source"],
            "stale_after_minutes": w.get("stale_after_minutes", 1440),
            "data": w.get("data") or {}}

class DashIn(BaseModel):
    slug: str; title: str; visibility: str = "private"
    layout: str = "grid-2col"; widgets: list[dict] = []

@app.post("/api/dashboards")
def create_dash(body: DashIn, request: Request):
    a = get_actor(request)
    if a.kind == "agent" and not a.has_scope("dashboard:refresh"):
        raise HTTPException(403, "missing scope dashboard:refresh")
    if not a.user_id:
        raise HTTPException(403, "agent token has no owner user")
    if dash_row(body.slug):
        raise HTTPException(409, "slug exists")
    widgets = [validate_widget(w) for w in body.widgets]
    c = db.conn(); did = new_id("db_")
    c.execute("INSERT INTO dashboards(id,slug,title,owner_id,visibility,layout,created_at,updated_at)"
              " VALUES(?,?,?,?,?,?,?,?)",
              (did, body.slug, body.title, a.user_id,
               "private" if a.kind == "agent" else body.visibility,
               body.layout, now(), now()))
    c.execute("INSERT INTO dashboard_snapshots(id,dashboard_id,widgets_json,created_by,created_at)"
              " VALUES(?,?,?,?,?)",
              (new_id("snap_"), did, json.dumps(widgets, ensure_ascii=False), a.label, now()))
    c.commit()
    audit(a.label, "dashboard_create", body.slug)
    return {"slug": body.slug, "title": body.title, "widgets": widgets}

@app.get("/api/dashboards")
def list_dash(request: Request):
    a = get_actor(request)
    rows = db.conn().execute("SELECT * FROM dashboards ORDER BY updated_at DESC").fetchall()
    return {"dashboards": [{"slug": r["slug"], "title": r["title"], "visibility": r["visibility"],
                            "layout": r["layout"], "updated_at": r["updated_at"]}
                           for r in rows if can_read_dash(a, r)]}

def latest_widgets(did):
    row = db.conn().execute(
        "SELECT widgets_json, created_at, created_by FROM dashboard_snapshots "
        "WHERE dashboard_id=? ORDER BY created_at DESC LIMIT 1", (did,)).fetchone()
    if not row:
        return [], None, None
    return json.loads(row["widgets_json"]), row["created_at"], row["created_by"]

@app.get("/api/dashboards/{slug}")
def get_dash(slug: str, request: Request):
    a = get_actor(request)
    d = dash_row(slug)
    if not d or not can_read_dash(a, d):
        raise HTTPException(404, "dashboard not found")
    widgets, snap_at, snap_by = latest_widgets(d["id"])
    return {"slug": d["slug"], "title": d["title"], "visibility": d["visibility"],
            "layout": d["layout"], "widgets": widgets,
            "snapshot_at": snap_at, "snapshot_by": snap_by}

class RefreshIn(BaseModel):
    widgets: Optional[list[dict]] = None
    widget: Optional[dict] = None

@app.post("/api/dashboards/{slug}/refresh")
def refresh_dash(slug: str, body: RefreshIn, request: Request):
    a = get_actor(request)
    if a.kind == "agent" and not a.has_scope("dashboard:refresh"):
        raise HTTPException(403, "missing scope dashboard:refresh")
    d = dash_row(slug)
    if not d or not can_read_dash(a, d):
        raise HTTPException(404, "dashboard not found")
    if a.kind == "user" and not (a.user["role"] == "admin" or d["owner_id"] == a.user_id):
        raise HTTPException(403, "owner only")
    if body.widgets is not None:
        widgets = [validate_widget(w) for w in body.widgets]
    elif body.widget is not None:
        widgets, _, _ = latest_widgets(d["id"])
        w = validate_widget(body.widget)
        widgets = [x for x in widgets if x["widget_id"] != w["widget_id"]] + [w]
    else:
        raise HTTPException(422, "provide widgets or widget")
    c = db.conn()
    c.execute("INSERT INTO dashboard_snapshots(id,dashboard_id,widgets_json,created_by,created_at)"
              " VALUES(?,?,?,?,?)",
              (new_id("snap_"), d["id"], json.dumps(widgets, ensure_ascii=False), a.label, now()))
    # retain last 30 snapshots
    c.execute("DELETE FROM dashboard_snapshots WHERE dashboard_id=? AND id NOT IN "
              "(SELECT id FROM dashboard_snapshots WHERE dashboard_id=? ORDER BY created_at DESC LIMIT 30)",
              (d["id"], d["id"]))
    c.execute("UPDATE dashboards SET updated_at=? WHERE id=?", (now(), d["id"]))
    c.commit()
    audit(a.label, "dashboard_refresh", slug, {"widgets": len(widgets)})
    return {"ok": True, "widgets": len(widgets), "snapshot_at": now()}

@app.get("/api/dashboards/{slug}/snapshots")
def dash_snapshots(slug: str, request: Request):
    a = get_actor(request)
    d = dash_row(slug)
    if not d or not can_read_dash(a, d):
        raise HTTPException(404, "dashboard not found")
    rows = db.conn().execute(
        "SELECT id,created_by,created_at FROM dashboard_snapshots WHERE dashboard_id=? "
        "ORDER BY created_at DESC", (d["id"],)).fetchall()
    return {"snapshots": [dict(r) for r in rows]}

# ---------- assets / share / export ----------
ASSET_MIMES = {"image/png","image/jpeg","image/webp","image/gif","application/pdf",
               "text/plain","text/markdown","application/zip"}

@app.post("/api/assets")
async def upload_asset(request: Request, file: UploadFile = File(...)):
    a = get_actor(request)
    if file.content_type not in ASSET_MIMES:
        raise HTTPException(422, f"mime not allowed: {file.content_type}")
    data = await file.read()
    if len(data) > 50 * 1024 * 1024:
        raise HTTPException(413, "file too large")
    sha = hashlib.sha256(data).hexdigest()
    c = db.conn()
    existing = c.execute("SELECT * FROM assets WHERE sha256=?", (sha,)).fetchone()
    if existing:
        return {"asset_id": existing["id"], "sha256": sha, "deduplicated": True}
    rel = os.path.join("assets", sha[:2], sha)
    path = os.path.join(db.data_dir(), rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    aid = new_id("asset_")
    safe_name = re.sub(r"[^\w.\-]", "_", file.filename or "file")
    c.execute("INSERT INTO assets(id,sha256,filename,mime,size,path,created_by,created_at)"
              " VALUES(?,?,?,?,?,?,?,?)",
              (aid, sha, safe_name, file.content_type, len(data), rel, a.label, now()))
    c.commit()
    audit(a.label, "asset_upload", safe_name, {"size": len(data)})
    return {"asset_id": aid, "sha256": sha, "size": len(data)}

@app.get("/api/assets/{asset_id}")
def download_asset(asset_id: str, request: Request):
    get_actor(request)
    row = db.conn().execute("SELECT * FROM assets WHERE id=?", (asset_id,)).fetchone()
    if not row:
        raise HTTPException(404, "asset not found")
    return FileResponse(os.path.join(db.data_dir(), row["path"]),
                        media_type=row["mime"], filename=row["filename"])

class ShareIn(BaseModel):
    expires_days: Optional[int] = 30

@app.post("/api/spaces/{slug}/share")
def share_space(slug: str, body: ShareIn, request: Request):
    a = get_actor(request)
    sp = get_space_or_404(a, slug)
    if a.kind != "user" or not (a.user["role"] == "admin" or sp["owner_id"] == a.user_id):
        raise HTTPException(403, "owner only")
    raw = "shr_" + secrets.token_hex(20)
    exp = (datetime.now(timezone.utc) + timedelta(days=body.expires_days)).isoformat() if body.expires_days else None
    db.conn().execute(
        "INSERT INTO share_links(id,token_hash,space_id,expires_at,created_by,created_at) VALUES(?,?,?,?,?,?)",
        (new_id("share_"), hash_token(raw), sp["id"], exp, a.label, now()))
    db.conn().commit()
    audit(a.label, "share_create", slug, {"expires_at": exp})
    return {"share_token": raw, "expires_at": exp, "url": f"/shared/{raw}"}

@app.get("/api/shared/{token}")
def shared_space(token: str, request: Request):
    row = db.conn().execute(
        "SELECT * FROM share_links WHERE token_hash=? AND revoked=0", (hash_token(token),)).fetchone()
    if not row or (row["expires_at"] and row["expires_at"] < now()):
        raise HTTPException(404, "share link invalid or expired")
    sp = db.conn().execute("SELECT * FROM spaces WHERE id=?", (row["space_id"],)).fetchone()
    audit("share-link", "share_access", sp["slug"], ip=request.client.host)
    return space_public(sp, current_blocks(sp["id"]))

def render_block_html(b):
    d, t = b["data"], b["type"]
    import html as H
    if t == "heading":
        lvl = min(max(int(d.get("level", 2)), 1), 3)
        anchor = d.get("anchor") or re.sub(r"\s+", "-", d.get("text", ""))[:60]
        return f'<h{lvl} id="{H.escape(anchor)}">{H.escape(d.get("text",""))}</h{lvl}>'
    if t == "paragraph":
        return md_to_html(d.get("md", ""))
    if t == "entry":
        prio = {"must": "必读", "read": "推荐", "skim": "速览"}.get(d.get("priority"), "")
        parts = [f'<article class="entry" id="{b["id"]}">',
                 f'<h3><a href="{H.escape(d.get("source_url",""))}" rel="noopener noreferrer" target="_blank">'
                 f'{H.escape(d.get("title",""))}</a></h3>',
                 f'<p class="meta">{H.escape(d.get("date",""))} · {H.escape(d.get("category",""))} · {prio}'
                 f' · {H.escape(d.get("source_name",""))}</p>',
                 md_to_html(d.get("summary_md", ""))]
        if d.get("why_md"):
            parts.append("<p><strong>为何有用：</strong></p>" + md_to_html(d["why_md"]))
        if d.get("action_md"):
            parts.append("<p><strong>可执行动作：</strong></p>" + md_to_html(d["action_md"]))
        parts.append("</article>")
        return "\n".join(parts)
    if t == "table":
        cols = "".join(f"<th>{H.escape(str(c))}</th>" for c in d.get("columns", []))
        rows = "".join("<tr>" + "".join(f"<td>{H.escape(str(c))}</td>" for c in r) + "</tr>"
                       for r in d.get("rows", []))
        cap = f"<caption>{H.escape(d.get('caption',''))}</caption>" if d.get("caption") else ""
        return f"<table>{cap}<thead><tr>{cols}</tr></thead><tbody>{rows}</tbody></table>"
    if t == "stat_row":
        items = "".join(f'<div class="stat"><div class="stat-v">{H.escape(str(i.get("value","")))}</div>'
                        f'<div class="stat-l">{H.escape(str(i.get("label","")))}</div></div>'
                        for i in d.get("items", []))
        return f'<div class="stat-row">{items}</div>'
    if t == "callout":
        return f'<div class="callout {H.escape(d.get("tone","info"))}">{md_to_html(d.get("md",""))}</div>'
    if t == "card":
        badges = " ".join(f'<span class="badge">{H.escape(str(x))}</span>' for x in d.get("badges", []))
        return (f'<div class="card"><h3>{H.escape(d.get("title",""))}</h3>'
                f'<p class="meta">{H.escape(d.get("subtitle",""))}</p>{badges}'
                f'{md_to_html(d.get("detail_md",""))}</div>')
    if t == "quote":
        return f'<blockquote>{H.escape(d.get("text",""))}<footer>{H.escape(d.get("attribution",""))}</footer></blockquote>'
    if t == "divider":
        return "<hr>"
    if t == "raw_html":
        # exported file: raw html is dropped, never inlined
        return '<div class="callout warn">（原始 HTML 块在导出中已省略）</div>'
    return ""

EXPORT_CSS = ("body{font-family:system-ui,'Microsoft YaHei',sans-serif;max-width:900px;margin:0 auto;"
              "padding:24px;line-height:1.7;color:#1a1a1a}table{border-collapse:collapse;width:100%}"
              "th,td{border:1px solid #ddd;padding:6px 10px;text-align:left}.entry{border:1px solid #e5e5e5;"
              "border-radius:8px;padding:16px;margin:12px 0}.meta{color:#666;font-size:.9em}"
              ".stat-row{display:flex;gap:16px;flex-wrap:wrap}.stat{background:#f5f7fa;border-radius:8px;"
              "padding:12px 20px}.stat-v{font-size:1.6em;font-weight:700}.callout{background:#fff8e1;"
              "border-left:4px solid #f0b429;padding:12px 16px;margin:12px 0}.badge{background:#eef;"
              "border-radius:4px;padding:2px 8px;margin-right:4px}")

def export_html(sp, blocks):
    import html as H
    body = "\n".join(render_block_html(b) for b in blocks)
    return (f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{H.escape(sp["title"])}</title><style>{EXPORT_CSS}</style></head>'
            f'<body><h1>{H.escape(sp["title"])}</h1><p class="meta">{H.escape(sp["description"] or "")}</p>'
            f'{body}<hr><p class="meta">导出于 {now()} · octop-spaces</p></body></html>')

@app.post("/api/spaces/{slug}/export")
def export_space(slug: str, request: Request, format: str = "html"):
    a = get_actor(request)
    sp = get_space_or_404(a, slug)
    blocks = current_blocks(sp["id"])
    audit(a.label, "space_export", slug, {"format": format})
    if format == "md":
        lines = [f"# {sp['title']}", ""]
        for b in blocks:
            d = b["data"]
            if b["type"] == "heading":
                lines.append("#" * (int(d.get("level", 2)) + 1) + " " + d.get("text", ""))
            elif b["type"] == "entry":
                lines += [f"### [{d.get('title','')}]({d.get('source_url','')})",
                          f"{d.get('date','')} · {d.get('category','')} · {d.get('priority','')}",
                          d.get("summary_md", ""), ""]
            elif b["type"] in ("paragraph", "callout"):
                lines.append(d.get("md", ""))
            lines.append("")
        return PlainTextResponse("\n".join(lines), media_type="text/markdown")
    html_doc = export_html(sp, blocks)
    out = os.path.join(db.data_dir(), "exports", slug)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, f"{datetime.now().strftime('%Y-%m-%d')}.html"), "w", encoding="utf-8") as f:
        f.write(html_doc)
    return HTMLResponse(html_doc)

# ---------- frontend ----------
FRONTEND_DIR = os.environ.get(
    "OCTOP_SPACES_FRONTEND",
    os.path.join(os.path.dirname(__file__), "..", "..", "frontend"))

@app.get("/")
def index():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))

if os.path.isdir(FRONTEND_DIR):
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

@app.get("/{path:path}")
def spa_fallback(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "not found")
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
