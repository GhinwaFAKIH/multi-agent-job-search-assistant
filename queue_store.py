"""Durable single-machine queue. Atomic claim prevents duplicate email sends."""
import hashlib
import json
import secrets
import sqlite3
from pathlib import Path
from config import PRIVATE

DB = PRIVATE / "applications.sqlite3"

def connect():
    db = sqlite3.connect(DB, timeout=30)
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS applications (
        id INTEGER PRIMARY KEY, url TEXT UNIQUE NOT NULL, job_json TEXT NOT NULL,
        cv TEXT NOT NULL, letter TEXT NOT NULL, language TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'pending', recipient TEXT, subject TEXT, body TEXT,
        nonce TEXT, attachment_hash TEXT, message_id TEXT, notified INTEGER DEFAULT 0,
        updated TEXT DEFAULT CURRENT_TIMESTAMP
    )""")
    return db

def rowdict(row):
    if row is None: return None
    d = dict(row)
    d["job"] = json.loads(d.pop("job_json"))
    return d

def get(application_id):
    with connect() as db:
        return rowdict(db.execute("SELECT * FROM applications WHERE id=?", (application_id,)).fetchone())

def find(url):
    with connect() as db:
        return rowdict(db.execute("SELECT * FROM applications WHERE url=?", (url,)).fetchone())

def add(job, cv, letter, language):
    with connect() as db:
        db.execute("""INSERT OR IGNORE INTO applications(url, job_json, cv, letter, language)
                      VALUES(?,?,?,?,?)""",
                   (job["url"], json.dumps(job, ensure_ascii=False), str(cv), str(letter), language))
        return rowdict(db.execute("SELECT * FROM applications WHERE url=?", (job["url"],)).fetchone())

def list_items(states=None, limit=100):
    with connect() as db:
        if states:
            placeholders = ",".join("?" for _ in states)
            rows = db.execute(f"SELECT * FROM applications WHERE state IN ({placeholders}) ORDER BY id DESC LIMIT ?", (*states, limit))
        else:
            rows = db.execute("SELECT * FROM applications ORDER BY id DESC LIMIT ?", (limit,))
        return [rowdict(row) for row in rows]

def mark_notified(application_id):
    with connect() as db:
        db.execute("UPDATE applications SET notified=1 WHERE id=?", (application_id,))

def attachment_hash(cv, letter):
    h = hashlib.sha256()
    for p in (cv, letter):
        h.update(hashlib.sha256(Path(p).read_bytes()).digest())
    return h.hexdigest()

def prepare(application_id, recipient, subject, body):
    row = get(application_id)
    if not row: raise ValueError("No such application")
    digest = attachment_hash(row["cv"], row["letter"])
    nonce = secrets.token_hex(12)
    with connect() as db:
        changed = db.execute("""UPDATE applications SET recipient=?,subject=?,body=?,nonce=?,
          attachment_hash=?,state='previewed',updated=CURRENT_TIMESTAMP
          WHERE id=? AND state IN ('pending','previewed')""",
          (recipient, subject, body, nonce, digest, application_id)).rowcount
    if changed != 1: raise ValueError("Application cannot be prepared in its current state")
    return get(application_id)

def claim(application_id, nonce):
    # No automatic retry after the claim: a crash or network timeout may follow a successful send.
    with connect() as db:
        n = db.execute("""UPDATE applications SET state='sending',updated=CURRENT_TIMESTAMP
            WHERE id=? AND state='previewed' AND nonce=?""", (application_id, nonce)).rowcount
    return get(application_id) if n == 1 else None

def transition(application_id, expected, new, message_id=None):
    placeholders = ",".join("?" for _ in expected)
    with connect() as db:
        return db.execute(f"""UPDATE applications SET state=?,message_id=COALESCE(?,message_id),
          updated=CURRENT_TIMESTAMP WHERE id=? AND state IN ({placeholders})""",
          (new, message_id, application_id, *expected)).rowcount == 1

def replace_letter(application_id, letter):
    """Invalidate old approval tokens; preserve prior draft file for manual inspection."""
    with connect() as db:
        return db.execute("""UPDATE applications SET letter=?, state='pending',
             recipient=NULL, subject=NULL, body=NULL, nonce=NULL, attachment_hash=NULL,
             notified=0, updated=CURRENT_TIMESTAMP WHERE id=? AND state IN ('pending','previewed')""",
             (str(letter), application_id)).rowcount == 1
