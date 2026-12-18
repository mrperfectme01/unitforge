"""Vector index over code chunks: pgvector when DATABASE_URL is set, in-memory numpy otherwise."""

from __future__ import annotations

import hashlib
import os
import re
from collections.abc import Collection

import numpy as np

from .chunker import Chunk

DIM = 512
_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _split_ident(tok: str) -> list[str]:
    parts = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", tok).replace("_", " ").lower().split()
    return [*parts, tok.lower()]


def embed(text: str) -> np.ndarray:
    """Deterministic feature-hashing embedding of identifier sub-tokens (no network, no model)."""
    v = np.zeros(DIM, dtype=np.float32)
    for tok in _TOKEN_RE.findall(text):
        for t in _split_ident(tok):
            h = int.from_bytes(hashlib.blake2b(t.encode(), digest_size=8).digest(), "little")
            v[h % DIM] += 1.0 if (h >> 63) & 1 else -1.0
    n = np.linalg.norm(v)
    return v / n if n else v


class InMemoryStore:
    backend = "memory"

    def __init__(self) -> None:
        self.chunks: list[Chunk] = []
        self.matrix = np.zeros((0, DIM), dtype=np.float32)

    def add(self, chunks: list[Chunk]) -> None:
        self.chunks.extend(chunks)
        self.matrix = np.vstack([self.matrix] + [embed(c.code)[None, :] for c in chunks])

    def search(self, query: str, k: int = 5, exclude: Collection[str] = ()) -> list[tuple[Chunk, float]]:
        if not self.chunks:
            return []
        scores = self.matrix @ embed(query)
        order = np.argsort(-scores)
        out = [(self.chunks[i], float(scores[i])) for i in order if self.chunks[i].id not in exclude]
        return out[:k]


class PgVectorStore:
    """Same interface, backed by Postgres + pgvector (used on AWS RDS)."""

    backend = "pgvector"

    def __init__(self, dsn: str, namespace: str) -> None:
        import psycopg  # optional dependency

        self.conn = psycopg.connect(dsn, autocommit=True)
        self.ns = namespace
        self.chunks: dict[str, Chunk] = {}
        with self.conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            cur.execute(f"""CREATE TABLE IF NOT EXISTS code_chunks (
                ns text, id text, path text, qualname text, code text,
                embedding vector({DIM}), PRIMARY KEY (ns, id))""")
            cur.execute("DELETE FROM code_chunks WHERE ns = %s", (namespace,))

    @staticmethod
    def _lit(v: np.ndarray) -> str:
        return "[" + ",".join(f"{x:.6f}" for x in v) + "]"

    def add(self, chunks: list[Chunk]) -> None:
        with self.conn.cursor() as cur:
            for c in chunks:
                self.chunks[c.id] = c
                cur.execute(
                    "INSERT INTO code_chunks VALUES (%s,%s,%s,%s,%s,%s::vector) ON CONFLICT DO NOTHING",
                    (self.ns, c.id, c.path, c.qualname, c.code, self._lit(embed(c.code))),
                )

    def search(self, query: str, k: int = 5, exclude: Collection[str] = ()) -> list[tuple[Chunk, float]]:
        with self.conn.cursor() as cur:
            cur.execute(
                """SELECT id, 1 - (embedding <=> %s::vector) FROM code_chunks
                           WHERE ns = %s ORDER BY embedding <=> %s::vector LIMIT %s""",
                (self._lit(embed(query)), self.ns, self._lit(embed(query)), k + len(exclude)),
            )
            rows = cur.fetchall()
        return [(self.chunks[i], float(s)) for i, s in rows if i not in exclude][:k]


def get_store(namespace: str):
    dsn = os.getenv("DATABASE_URL")
    if not dsn and os.getenv("DB_HOST") and os.getenv("DB_SECRET"):  # ECS: RDS-managed secret JSON
        import json
        from urllib.parse import quote

        sec = json.loads(os.environ["DB_SECRET"])
        dsn = f"postgresql://{sec['username']}:{quote(sec['password'])}@{os.environ['DB_HOST']}:5432/unitforge"
    return PgVectorStore(dsn, namespace) if dsn else InMemoryStore()


class Retriever:
    """Hybrid retrieval: call-graph neighbours first (exact), vector similarity to fill up to k.

    Callees tell the writer what the changed code depends on, callers show how it is used, and the
    owner's constructor shows how to build the object under test.
    """

    def __init__(self, chunks: list[Chunk], store) -> None:
        self.chunks = [c for c in chunks if c.kind != "class"]
        self.store = store
        self.by_name: dict[str, list[Chunk]] = {}
        for c in self.chunks:
            self.by_name.setdefault(c.name, []).append(c)

    def retrieve(self, target: dict, k: int = 6) -> list[dict]:
        picked: dict[str, tuple[Chunk, str, float]] = {}

        def add(c: Chunk, why: str, score: float = 1.0) -> None:
            if c.id != target["id"] and c.id not in picked and c.lang == target["lang"]:
                picked[c.id] = (c, why, score)

        if target.get("owner"):
            for c in self.by_name.get("__init__", []) + self.by_name.get(target["owner"].split(".")[-1], []):
                if c.owner == target["owner"] and c.kind == "constructor":
                    add(c, "constructor")
        for name in target.get("calls", []):
            same_file = sorted(self.by_name.get(name, []), key=lambda c: c.path != target["path"])
            for c in same_file[:2]:
                add(c, "callee")
        for c in self.chunks:
            if target["name"] in c.calls:
                add(c, "caller")
        graph = list(picked.values())[:k]
        picked = {c.id: (c, w, s) for c, w, s in graph}
        if len(picked) < k:
            for c, s in self.store.search(target["code"], k=k + 1, exclude={target["id"], *picked}):
                if c.kind != "class":
                    add(c, "similar", s)
                if len(picked) >= k:
                    break
        return [{**c.to_dict(), "why": why, "score": round(score, 3)} for c, why, score in picked.values()]
