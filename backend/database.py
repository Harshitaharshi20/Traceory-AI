from contextlib import contextmanager
import json
import sqlite3
from datetime import datetime,timezone
from config import DB

def now():
    return datetime.now(timezone.utc).isoformat()

@contextmanager
def db():
    conn=sqlite3.connect(DB,timeout=15)
    conn.row_factory=sqlite3.Row
    conn.execute('PRAGMA foreign_keys=ON')
    conn.execute('PRAGMA busy_timeout=15000')
    try:
        with conn: yield conn
    finally: conn.close()

def init():
    with db() as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript('''
        CREATE TABLE IF NOT EXISTS users(
            id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, password TEXT NOT NULL, created TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions(
            token_hash TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS copies(
            id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), label TEXT NOT NULL, filename TEXT NOT NULL,
            mode TEXT NOT NULL CHECK(mode IN ('file','live')), source_sha256 TEXT, created TEXT NOT NULL,
            metrics TEXT NOT NULL DEFAULT '{}', has_video INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('ready','pending','streaming','complete','failed'))
        );
        CREATE TABLE IF NOT EXISTS jobs(
            id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), kind TEXT NOT NULL CHECK(kind IN ('embed','verify')),
            filename TEXT NOT NULL,label TEXT NOT NULL,source_sha256 TEXT NOT NULL, marker_id TEXT,
            status TEXT NOT NULL CHECK(status IN ('queued','running','succeeded','failed')),
            progress INTEGER NOT NULL DEFAULT 0, mode TEXT NOT NULL DEFAULT 'file' CHECK(mode IN ('file','live')), created TEXT NOT NULL, started TEXT, completed TEXT,
            result TEXT,error TEXT
        );
        CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id TEXT NOT NULL REFERENCES users(id), job_id TEXT REFERENCES jobs(id),
            event_type TEXT NOT NULL, created TEXT NOT NULL, message TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS jobs_owner ON jobs(owner_id,created DESC);
        CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status);
        CREATE INDEX IF NOT EXISTS copies_owner ON copies(owner_id,created DESC);
        CREATE INDEX IF NOT EXISTS events_owner ON events(owner_id,id DESC);
        ''')
        if 'mode' not in [r['name'] for r in c.execute("PRAGMA table_info(jobs)")]:
            c.execute("ALTER TABLE jobs ADD COLUMN mode TEXT NOT NULL DEFAULT 'file'")
        c.execute("UPDATE copies SET status='failed' WHERE status='streaming'")
        c.execute("UPDATE jobs SET status='failed',completed=?,error='Live connection interrupted by restart.' WHERE mode='live' AND status IN ('queued','running')",(now(),))

def event(c,owner,event_type,message,job=None):
    c.execute('INSERT INTO events(owner_id,job_id,event_type,created,message) VALUES (?,?,?,?,?)',
              (owner,job,event_type,now(),message))

def public_job(row):
    out=dict(row)
    out.pop('owner_id',None);out.pop('marker_id',None)
    out['result']=json.loads(out['result']) if out['result'] else None
    return out

def public_copy(row):
    out=dict(row);out.pop('owner_id',None)
    out['metrics']=json.loads(out['metrics']);out['has_video']=bool(out['has_video'])
    return out
