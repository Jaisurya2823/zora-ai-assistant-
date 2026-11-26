import hashlib
import logging
import os
from typing import Any, Dict, List, Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)

_CHUNK_SIZE = 800   # chars per chunk
_CHUNK_OVERLAP = 100


def _chunk_text(text: str, size: int = _CHUNK_SIZE, overlap: int = _CHUNK_OVERLAP) -> List[str]:
    """Split text into overlapping chunks."""
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        chunks.append(text[start:end])
        if end == len(text):
            break
        start += size - overlap
    return chunks


class RAGTool(BaseTool):
    """
    RAG (Retrieval-Augmented Generation) tool.
    Indexes documents into the vector/FTS5 store and answers questions from them.
    """

    name = "rag_query"
    description = (
        "Search your indexed documents and files to answer questions. "
        "Use this when the user asks about content they've shared or uploaded."
    )
    scope = "general"

    def __init__(self, searcher=None) -> None:
        self._searcher = searcher  # HybridSearcher — injected at startup

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Question or search query for your documents",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of passages to return (default 4)",
                },
            },
            "required": ["query"],
        }

    async def run(self, query: str, max_results: int = 4) -> str:
        if not self._searcher:
            return "Document search is not available (searcher not initialized)."

        results = self._searcher.search(query, k=max_results)
        if not results:
            return f"No relevant documents found for: {query}"

        parts = []
        for i, r in enumerate(results, 1):
            source = f" [{r.source}]" if r.source else ""
            parts.append(f"[{i}]{source}\n{r.content[:500]}")

        return "\n\n---\n\n".join(parts)


class DocumentIndexTool(BaseTool):
    """
    Index a document (file path or raw text) into Zora's memory store.
    """

    name = "index_document"
    description = (
        "Index a file or text into Zora's memory so you can search it later. "
        "Provide either a file path or raw text content."
    )
    scope = "general"

    def __init__(self, searcher=None, workspace_dir: str = "") -> None:
        self._searcher = searcher
        self._workspace = workspace_dir

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "description": "File path or a label for the text",
                },
                "text": {
                    "type": "string",
                    "description": "Text content to index (if not reading from file)",
                },
            },
            "required": ["source"],
        }

    async def run(self, source: str, text: str = "") -> str:
        if not self._searcher:
            return "Document indexing is not available."

        # Load file if text not provided
        if not text:
            path = source if os.path.isabs(source) else os.path.join(self._workspace, source)
            if not os.path.isfile(path):
                return f"File not found: {path}"
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    text = f.read()
            except Exception as exc:
                return f"Could not read file: {exc}"

        if not text.strip():
            return "Nothing to index — empty content."

        chunks = _chunk_text(text)
        indexed = 0
        for i, chunk in enumerate(chunks):
            chunk_id = hashlib.sha256(f"{source}:{i}:{chunk[:50]}".encode()).hexdigest()[:32]
            try:
                self._searcher.index_text(chunk_id, chunk, source=source)
                indexed += 1
            except Exception as exc:
                logger.warning("Failed to index chunk %d from '%s': %s", i, source, exc)

        return f"Indexed {indexed} chunk(s) from '{source}' into memory."
