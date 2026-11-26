import logging
import math
from dataclasses import dataclass, field
from typing import List, Optional

from zora.db.manager import ZoraDB
from zora.memory.embeddings import EmbeddingManager

logger = logging.getLogger(__name__)


@dataclass
class SearchResult:
    chunk_id: str
    content: str
    source: str
    score: float
    method: str  # "vector", "fts5", "like"


class HybridSearcher:
    """
    Three-stage hybrid search:
      1. Vector KNN (sqlite-vec) when available
      2. FTS5 BM25 full-text search
      3. LIKE fallback when FTS5 returns nothing
    No external cache — in-memory LRU for this session only.
    """

    def __init__(self, db: ZoraDB, embedder: Optional[EmbeddingManager] = None) -> None:
        self._db = db
        self._embedder = embedder
        self._vec_available = False
        if embedder:
            self._vec_available = db.ensure_vector_table(embedder.dims)

    # ------------------------------------------------------------------
    # Vector search
    # ------------------------------------------------------------------
    def _search_vector(self, query: str, k: int = 5) -> List[SearchResult]:
        if not self._vec_available or self._embedder is None:
            return []
        try:
            vec = self._embedder.embed(query)
            # sqlite-vec expects a binary blob
            import struct
            blob = struct.pack(f"{len(vec)}f", *vec)
            conn = self._db.get_connection()
            rows = conn.execute(
                """
                SELECT c.id, c.content, c.source,
                       v.distance AS dist
                FROM chunks_vec v
                JOIN chunks c ON c.rowid = v.rowid
                ORDER BY v.distance
                LIMIT ?
                """,
                (k,),
            ).fetchall()
            out = []
            for r in rows:
                # Convert distance to similarity score (1 / (1 + dist))
                sim = 1.0 / (1.0 + float(r["dist"]))
                out.append(SearchResult(
                    chunk_id=r["id"],
                    content=r["content"],
                    source=r["source"] or "",
                    score=sim,
                    method="vector",
                ))
            return out
        except Exception as exc:
            logger.debug("Vector search failed: %s", exc)
            return []

    # ------------------------------------------------------------------
    # FTS5 search
    # ------------------------------------------------------------------
    def _search_fts5(self, query: str, k: int = 5) -> List[SearchResult]:
        try:
            conn = self._db.get_connection()
            # Sanitize query for FTS5 (escape quotes)
            safe_q = query.replace('"', '""')
            rows = conn.execute(
                """
                SELECT c.id, c.content, c.source,
                       -bm25(chunks_fts) AS bm25_score
                FROM chunks_fts
                JOIN chunks c ON c.rowid = chunks_fts.rowid
                WHERE chunks_fts MATCH ?
                ORDER BY bm25_score DESC
                LIMIT ?
                """,
                (safe_q, k),
            ).fetchall()
            out = []
            for r in rows:
                raw = float(r["bm25_score"])
                # Normalize BM25 score to 0-1 range
                score = 1.0 / (1.0 + math.exp(-raw * 0.1))
                out.append(SearchResult(
                    chunk_id=r["id"],
                    content=r["content"],
                    source=r["source"] or "",
                    score=score,
                    method="fts5",
                ))
            return out
        except Exception as exc:
            logger.debug("FTS5 search failed: %s", exc)
            return []

    # ------------------------------------------------------------------
    # LIKE fallback
    # ------------------------------------------------------------------
    def _search_like(self, query: str, k: int = 5) -> List[SearchResult]:
        try:
            conn = self._db.get_connection()
            pattern = f"%{query}%"
            rows = conn.execute(
                "SELECT id, content, source FROM chunks WHERE content LIKE ? LIMIT ?",
                (pattern, k),
            ).fetchall()
            return [
                SearchResult(
                    chunk_id=r["id"],
                    content=r["content"],
                    source=r["source"] or "",
                    score=0.3,
                    method="like",
                )
                for r in rows
            ]
        except Exception as exc:
            logger.debug("LIKE search failed: %s", exc)
            return []

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def search(self, query: str, k: int = 5) -> List[SearchResult]:
        """Run hybrid search and return top-k de-duplicated results."""
        if not query.strip():
            return []

        seen: dict[str, SearchResult] = {}

        # Stage 1: vector
        for r in self._search_vector(query, k):
            seen[r.chunk_id] = r

        # Stage 2: FTS5
        for r in self._search_fts5(query, k):
            if r.chunk_id in seen:
                # Combine scores
                seen[r.chunk_id].score = max(seen[r.chunk_id].score, r.score)
            else:
                seen[r.chunk_id] = r

        # Stage 3: LIKE fallback when nothing found
        if not seen:
            for r in self._search_like(query, k):
                seen[r.chunk_id] = r

        results = sorted(seen.values(), key=lambda x: x.score, reverse=True)
        return results[:k]

    def index_text(self, chunk_id: str, text: str, source: str = "") -> None:
        """Index a text chunk into chunks table (FTS5 trigger fires automatically)."""
        conn = self._db.get_connection()
        conn.execute(
            "INSERT OR REPLACE INTO chunks(id, content, source) VALUES (?,?,?)",
            (chunk_id, text, source),
        )
        # Index vector if available
        if self._vec_available and self._embedder:
            try:
                vec = self._embedder.embed(text)
                import struct
                blob = struct.pack(f"{len(vec)}f", *vec)
                row = conn.execute(
                    "SELECT rowid FROM chunks WHERE id=?", (chunk_id,)
                ).fetchone()
                if row:
                    conn.execute(
                        "INSERT OR REPLACE INTO chunks_vec(rowid, embedding) VALUES (?,?)",
                        (row["rowid"], blob),
                    )
            except Exception as exc:
                logger.debug("Vector index failed for chunk %s: %s", chunk_id, exc)
        conn.commit()
