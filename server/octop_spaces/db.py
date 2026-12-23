import os, sqlite3, threading

_lock = threading.Lock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE,
  password_hash TEXT, role TEXT NOT NULL DEFAULT 'member',
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS spaces (
  id TEXT PRIMARY KEY, slug TEXT UNIQUE NOT NULL,
  title TEXT NOT NULL, description TEXT DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'report',
  owner_id TEXT NOT NULL REFERENCES users(id),
  visibility TEXT NOT NULL DEFAULT 'private',
  icon TEXT DEFAULT '', color TEXT DEFAULT '',
  tags_json TEXT DEFAULT '[]', settings_json TEXT DEFAULT '{}',
  current_version INTEGER NOT NULL DEFAULT 0,
  pinned INTEGER DEFAULT 0, archived INTEGER DEFAULT 0,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS space_versions (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id),
  version INTEGER NOT NULL, blocks_json TEXT NOT NULL,
  change_note TEXT DEFAULT '', created_by TEXT NOT NULL,
  created_at TEXT NOT NULL, UNIQUE(space_id, version));
CREATE TABLE IF NOT EXISTS blocks (
  id TEXT PRIMARY KEY, space_id TEXT NOT NULL REFERENCES spaces(id),
  position INTEGER NOT NULL, type TEXT NOT NULL, data_json TEXT NOT NULL,
  category TEXT, priority TEXT, entry_date TEXT, source_url TEXT,
  title TEXT, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_blocks_space ON blocks(space_id, position);
CREATE INDEX IF NOT EXISTS idx_blocks_entry ON blocks(space_id, category, priority);
CREATE TABLE IF NOT EXISTS space_members (
  space_id TEXT NOT NULL, user_id TEXT NOT NULL,
  permission TEXT NOT NULL DEFAULT 'read',
  PRIMARY KEY (space_id, user_id));
CREATE TABLE IF NOT EXISTS assets (
  id TEXT PRIMARY KEY, sha256 TEXT UNIQUE NOT NULL,
  filename TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL,
  path TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dashboards (
  id TEXT PRIMARY KEY, slug TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
  owner_id TEXT NOT NULL, visibility TEXT NOT NULL DEFAULT 'private',
  layout TEXT DEFAULT 'grid-2col', config_json TEXT NOT NULL DEFAULT '{}',
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dashboard_snapshots (
  id TEXT PRIMARY KEY, dashboard_id TEXT NOT NULL REFERENCES dashboards(id),
  widgets_json TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS dashboard_members (
  dashboard_id TEXT NOT NULL, user_id TEXT NOT NULL,
  permission TEXT NOT NULL DEFAULT 'read',
  PRIMARY KEY (dashboard_id, user_id));
CREATE TABLE IF NOT EXISTS share_links (
  id TEXT PRIMARY KEY, token_hash TEXT UNIQUE NOT NULL,
  space_id TEXT, dashboard_id TEXT, expires_at TEXT,
  created_by TEXT NOT NULL, created_at TEXT NOT NULL, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
  detail_json TEXT DEFAULT '{}', ip TEXT, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_tokens (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL,
  scopes_json TEXT NOT NULL, owner_agent TEXT NOT NULL,
  owner_user_id TEXT, expires_at TEXT, revoked INTEGER DEFAULT 0,
  created_at TEXT NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS blocks_fts USING fts5(
  block_id UNINDEXED, space_id UNINDEXED, content);
"""

def data_dir():
    d = os.environ.get("OCTOP_SPACES_DATA", os.path.join(os.getcwd(), "data"))
    os.makedirs(os.path.join(d, "assets"), exist_ok=True)
    os.makedirs(os.path.join(d, "exports"), exist_ok=True)
    return d

def conn():
    global _conn
    if _conn is None:
        path = os.path.join(data_dir(), "spaces.db")
        _conn = sqlite3.connect(path, check_same_thread=False)
        _conn.row_factory = sqlite3.Row
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("PRAGMA foreign_keys=ON")
        _conn.executescript(SCHEMA)
        _conn.commit()
    return _conn

def reset_for_tests():
    global _conn
    if _conn is not None:
        _conn.close(); _conn = None
