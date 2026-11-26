import hashlib
import logging
import struct
from typing import List, Optional

from zora.db.manager import ZoraDB

logger = logging.getLogger(__name__)

_MODEL_NAME = "all-MiniLM-L6-v2"
_DIMS = 384


class EmbeddingManager:
    """
    Local embedding engine using sentence-transformers (all-MiniLM-L6-v2).
    No external API key required. Caches embeddings in SQLite.
    """

    def __init__(self, db: ZoraDB) -> None:
        self._db = db
        self._model = None

    def _get_model(self):
        if self._model is None:
            try:
                from sentence_transformers import SentenceTransformer
                self._model = SentenceTransformer(_MODEL_NAME)
                logger.info("Loaded embedding model: %s (%d dims)", _MODEL_NAME, _DIMS)
            except ImportError:
                raise RuntimeError(
                    "sentence-transformers is not installed. "
                    "Run: pip install sentence-transformers"
                )
        return self._model

    def _text_hash(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _pack(self, vec: List[float]) -> bytes:
        return struct.pack(f"{len(vec)}f", *vec)

    def _unpack(self, blob: bytes) -> List[float]:
        n = len(blob) // 4
        return list(struct.unpack(f"{n}f", blob))

    def embed(self, text: str) -> List[float]:
        """Return embedding for text, using SQLite cache when available."""
        h = self._text_hash(text)
        conn = self._db.get_connection()

        row = conn.execute(
            "SELECT embedding FROM embedding_cache WHERE text_hash=?", (h,)
        ).fetchone()
        if row:
            return self._unpack(row["embedding"])

        model = self._get_model()
        vec = model.encode(text, normalize_embeddings=True).tolist()

        try:
            conn.execute(
                "INSERT OR REPLACE INTO embedding_cache(text_hash, embedding, dims) VALUES (?,?,?)",
                (h, self._pack(vec), len(vec)),
            )
            conn.commit()
        except Exception as exc:
            logger.warning("Embedding cache write failed: %s", exc)

        return vec

    def embed_batch(self, texts: List[str]) -> List[List[float]]:
        return [self.embed(t) for t in texts]

    @property
    def dims(self) -> int:
        return _DIMS
