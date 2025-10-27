import argparse
import os
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
# No markdown preview in classic NV

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
NOTES_DIR = DATA_DIR / "notes"
DB_PATH = DATA_DIR / "notes.db"
STATIC_DIR = ROOT / "static"

NOTES_DIR.mkdir(parents=True, exist_ok=True)
DATA_DIR.mkdir(parents=True, exist_ok=True)


def now_ts() -> int:
    return int(time.time())


def extract_title_body(content: str) -> Tuple[str, str]:
    content = content or ""
    lines = content.splitlines()
    title = lines[0].strip() if lines else ""
    body = "\n".join(lines[1:]) if len(lines) > 1 else ""
    return title, body


TAG_RE = re.compile(r"(?<!\w)#([A-Za-z0-9_\-]+)")


def extract_tags(content: str) -> List[str]:
    return sorted(set(TAG_RE.findall(content or "")))


@contextmanager
def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    yield conn
    conn.commit()
    conn.close()


def db_init():
    with db() as conn:
        c = conn.cursor()
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS notes (
              id TEXT PRIMARY KEY,
              created_at INTEGER,
              updated_at INTEGER,
              last_viewed_at INTEGER,
              open_count INTEGER DEFAULT 0
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS tags (
              tag TEXT NOT NULL,
              note_id TEXT NOT NULL,
              PRIMARY KEY(tag, note_id)
            )
            """
        )
        # FTS for title/body/tags (no content table; we manage manually)
        c.execute(
            """
            CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
              id UNINDEXED,
              title,
              body,
              tags
            )
            """
        )


def atomic_write(path: Path, data: str):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def note_path(note_id: str) -> Path:
    return NOTES_DIR / f"{note_id}.md"


def ensure_note_file(note_id: str, content: str):
    atomic_write(note_path(note_id), content)


def read_note_file(note_id: str) -> str:
    p = note_path(note_id)
    if not p.exists():
        raise FileNotFoundError
    return p.read_text(encoding="utf-8")


def upsert_note_index(conn: sqlite3.Connection, note_id: str, title: str, body: str, tags: List[str]):
    ts = now_ts()
    c = conn.cursor()
    # notes table
    c.execute("SELECT id FROM notes WHERE id=?", (note_id,))
    if c.fetchone() is None:
        c.execute(
            "INSERT INTO notes (id, created_at, updated_at) VALUES (?, ?, ?)",
            (note_id, ts, ts),
        )
    else:
        c.execute("UPDATE notes SET updated_at=? WHERE id=?", (ts, note_id))

    # fts
    c.execute("DELETE FROM notes_fts WHERE id=?", (note_id,))
    c.execute(
        "INSERT INTO notes_fts (id, title, body, tags) VALUES (?, ?, ?, ?)",
        (note_id, title, body, ""),
    )


def delete_note(conn: sqlite3.Connection, note_id: str):
    c = conn.cursor()
    c.execute("DELETE FROM notes WHERE id=?", (note_id,))
    c.execute("DELETE FROM notes_fts WHERE id=?", (note_id,))
    c.execute("DELETE FROM tags WHERE note_id=?", (note_id,))


def snippet(text: str, max_len: int = 160) -> str:
    s = (text or "").strip().replace("\n", " ")
    if len(s) > max_len:
        s = s[: max_len - 1] + "…"
    return s


app = FastAPI(title="NV")


class NoteCreate(BaseModel):
    title: Optional[str] = None
    content: Optional[str] = None


class NoteUpdate(BaseModel):
    content: Optional[str] = None


@app.on_event("startup")
def on_startup():
    db_init()


def _parse_search(q: str):
    # Return dict with terms (fts), tags (#tag), neg (excluded plain terms)
    terms: List[str] = []
    neg: List[str] = []
    if not q:
        return {"terms": terms, "tags": tags, "neg": neg}
    # very light tokenizer; split on whitespace
    parts = q.strip().split()
    for p in parts:
        if p.startswith('-') and len(p) > 1:
            t = re.sub(r'[^A-Za-z0-9_\-]', ' ', p[1:]).strip()
            if t:
                neg.append(t)
            continue
        # normal term: strip punctuation except word chars and dashes/underscores
        t = re.sub(r'[^A-Za-z0-9_\-]', ' ', p).strip()
        if t:
            terms.append(t)
    return {"terms": terms, "neg": neg}


@app.get("/api/notes")
def list_notes(q: Optional[str] = None, limit: int = 50):
    with db() as conn:
        c = conn.cursor()
        limit = max(1, min(200, limit))
        parsed = _parse_search(q or '')

        rows = []
        if parsed["terms"]:
            # FTS query with ranking boosts
            search_text = " ".join(parsed["terms"]).strip()
            boost_exact = 10.0
            boost_prefix = 5.0
            base_sql = (
                "SELECT f.id, f.title, n.updated_at, n.last_viewed_at, n.open_count, "
                " (bm25(notes_fts)"
                "  - CASE WHEN lower(f.title) = lower(?) THEN ? ELSE 0 END"
                "  - CASE WHEN lower(f.title) LIKE lower(? || '%') THEN ? ELSE 0 END"
                "  - (COALESCE(n.open_count,0) * 0.05)"
                ") AS score"
                " FROM notes_fts f JOIN notes n ON n.id = f.id"
                " WHERE notes_fts MATCH ?"
            )
            params: List[object] = [search_text, boost_exact, search_text, boost_prefix, search_text]
            base_sql += " ORDER BY score ASC LIMIT ?"
            params.append(limit)
            c.execute(base_sql, tuple(params))
            rows = c.fetchall()
        else:
            c.execute(
                """
                SELECT f.id, f.title, n.updated_at, n.last_viewed_at, n.open_count, 0 AS score
                FROM notes_fts f
                JOIN notes n ON n.id = f.id
                ORDER BY COALESCE(n.last_viewed_at, 0) DESC, n.updated_at DESC
                LIMIT ?
                """,
                (limit,),
            )
            rows = c.fetchall()

        results = []
        for r in rows:
            note_id = r["id"]
            try:
                content = read_note_file(note_id)
            except FileNotFoundError:
                content = ""
            _, body = extract_title_body(content)
            # negation filter (post-filtering for simplicity)
            combined = (r["title"] or "") + "\n" + body
            if any(n.lower() in combined.lower() for n in parsed["neg"]):
                continue
            results.append(
                {
                    "id": note_id,
                    "title": r["title"],
                    "snippet": snippet(body),
                    "updatedAt": r["updated_at"],
                    "lastViewedAt": r["last_viewed_at"],
                    "openCount": r["open_count"],
                }
            )
        # Prefer exact title match at the top if present
        if q:
            lower_q = q.strip().lower()
            results.sort(key=lambda x: (x["title"].lower() != lower_q,))
        return {"notes": results}


@app.post("/api/notes")
def create_note(payload: NoteCreate):
    title = (payload.title or "").strip()
    content = payload.content
    if not content:
        content = (title + "\n") if title else "\n"
    title, body = extract_title_body(content)
    note_id = uuid.uuid4().hex
    ensure_note_file(note_id, content)
    with db() as conn:
        upsert_note_index(conn, note_id, title, body, [])
    return {"id": note_id}


@app.get("/api/notes/{note_id}")
def get_note(note_id: str):
    try:
        content = read_note_file(note_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Note not found")
    title, _ = extract_title_body(content)
    with db() as conn:
        c = conn.cursor()
        c.execute("SELECT updated_at, last_viewed_at, open_count FROM notes WHERE id=?", (note_id,))
        row = c.fetchone()
    return {
        "id": note_id,
        "title": title,
        "content": content,
        "updatedAt": row["updated_at"] if row else None,
        "lastViewedAt": row["last_viewed_at"] if row else None,
        "openCount": row["open_count"] if row else 0,
    }


@app.put("/api/notes/{note_id}")
def put_note(note_id: str, payload: NoteUpdate):
    if payload.content is None:
        raise HTTPException(status_code=400, detail="content is required")
    content = payload.content
    title, body = extract_title_body(content)
    ensure_note_file(note_id, content)
    with db() as conn:
        upsert_note_index(conn, note_id, title, body, [])
    return {"ok": True}


@app.patch("/api/notes/{note_id}")
def patch_note(note_id: str, payload: NoteUpdate):
    try:
        current = read_note_file(note_id)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Note not found")
    content = payload.content if payload.content is not None else current
    title, body = extract_title_body(content)
    ensure_note_file(note_id, content)
    with db() as conn:
        upsert_note_index(conn, note_id, title, body, [])
    return {"ok": True}


@app.delete("/api/notes/{note_id}")
def delete_note_api(note_id: str):
    try:
        note_path(note_id).unlink(missing_ok=True)
    except Exception:
        pass
    with db() as conn:
        delete_note(conn, note_id)
    return {"ok": True}


@app.post("/api/notes/{note_id}/view")
def view_note(note_id: str):
    with db() as conn:
        c = conn.cursor()
        c.execute(
            "UPDATE notes SET open_count = COALESCE(open_count,0)+1, last_viewed_at=? WHERE id=?",
            (now_ts(), note_id),
        )
    return {"ok": True}


# removed preview and tags endpoints for classic NV parity


# Static files (UI)
app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default=os.getenv("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("PORT", "8000")))
    args = parser.parse_args()
    import uvicorn

    uvicorn.run(
        "server:app",
        host=args.host,
        port=args.port,
        reload=False,
        log_level="info",
    )


if __name__ == "__main__":
    main()
