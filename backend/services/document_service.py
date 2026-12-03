"""Uploaded documents: kept page by page, searched with BM25 (a standard word-match ranking).

Every search is limited to one owner, so nobody can search another person's files.
"""

import math
import re
from io import BytesIO
from typing import Any

from pypdf import PdfReader

from backend.db import connect, fetch_all, fetch_one

MAX_PAGES = 200
PART_CHARS = 2500
WORD = re.compile(r"[a-z0-9][a-z0-9.\-]*[a-z0-9]|[a-z0-9]")
STOP = set("a an and are as at be by can did do does for from has have how in is it its me my of on or show tell "
           "that the their this to was were what when where which who will with you your about document file pdf "
           "uploaded report say says please".split())


def words(text: str) -> list[str]:
    found = [w for w in WORD.findall(text.lower()) if w not in STOP]
    return [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in found]


def read_pages(filename: str, contents: bytes) -> list[str]:
    """The text of each page. Raises ValueError if there is none."""
    if filename.lower().endswith(".pdf"):
        try:
            pages = [(p.extract_text() or "").strip() for p in PdfReader(BytesIO(contents)).pages[:MAX_PAGES]]
        except Exception:
            raise ValueError("Unable to read PDF file.")
    else:
        text = contents.decode("utf-8", errors="ignore").strip()
        pages = [text[i:i + PART_CHARS].strip() for i in range(0, len(text), PART_CHARS)][:MAX_PAGES]
    pages = [p.replace("\x00", "") for p in pages]      # PostgreSQL text cannot hold NUL
    if not any(pages):
        raise ValueError("No readable text was found. The PDF may be scanned or image-based.")
    return pages


def save(owner: str, filename: str, pages: list[str]) -> int:
    with connect() as conn, conn.cursor() as cursor:
        cursor.execute("INSERT INTO documents (owner, filename, pages) VALUES (%s, %s, %s) RETURNING id",
                       (owner, filename[:200], len(pages)))
        document_id = cursor.fetchone()[0]
        for n, text in enumerate(pages, 1):
            if text:
                cursor.execute("INSERT INTO document_pages (document_id, page, text) VALUES (%s, %s, %s)", (document_id, n, text))
    return document_id


def listing(owner: str) -> list[dict[str, Any]]:
    return fetch_all("SELECT id, filename, pages, uploaded_at::text FROM documents WHERE owner = %s ORDER BY id DESC", (owner,))


def _passages(owner: str) -> list[dict]:
    rows = fetch_all("SELECT d.id AS document_id, d.filename, p.page, p.text FROM document_pages p "
                     "JOIN documents d ON d.id = p.document_id WHERE d.owner = %s ORDER BY d.id DESC, p.page LIMIT 2000", (owner,))
    out = []
    for r in rows:
        sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", r["text"]) if s.strip()]
        for i in range(0, len(sentences), 2):                  # two sentences per passage
            out.append({"document_id": r["document_id"], "filename": r["filename"], "page": r["page"],
                        "quote": " ".join(sentences[i:i + 2])[:600]})
    return out


def search(owner: str, query: str, limit: int = 4) -> list[dict[str, Any]]:
    """The passages that match best, each with its file and page. Empty if nothing matches."""
    passages = _passages(owner)
    wanted = set(words(query))
    if not passages or not wanted:
        return []
    bags = [words(p["quote"]) for p in passages]
    average = sum(map(len, bags)) / len(bags)
    frequency = {w: sum(w in b for b in bags) for w in wanted}
    scored = []
    for p, bag in zip(passages, bags):
        score = 0.0
        for w in wanted:
            n = bag.count(w)
            if n:
                rarity = math.log(1 + (len(bags) - frequency[w] + 0.5) / (frequency[w] + 0.5))
                score += rarity * n * 2.5 / (n + 1.5 * (0.25 + 0.75 * len(bag) / average))
        if score:
            scored.append((score, p))
    scored.sort(key=lambda s: -s[0])
    return [p | {"score": round(s, 2)} for s, p in scored[:max(1, min(int(limit), 10))]]


def opening(owner: str, limit: int = 5) -> list[dict[str, Any]]:
    """The first passage of each page of the newest document."""
    newest = fetch_one("SELECT id FROM documents WHERE owner = %s ORDER BY id DESC LIMIT 1", (owner,))
    seen, out = set(), []
    for p in _passages(owner) if newest else []:
        if p["document_id"] == newest["id"] and p["page"] not in seen:
            seen.add(p["page"])
            out.append(p)
    return out[:limit]
