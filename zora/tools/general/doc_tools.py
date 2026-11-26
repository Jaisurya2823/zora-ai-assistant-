"""
Zora Document + Data Analysis Tools
=====================================
Read, summarize, and analyze files from disk.

Tools:
  doc_read        — read PDF / Word (.docx) / text files; returns extracted text
  doc_summarize   — summarize a document with key points
  data_analyze    — analyze CSV / Excel files: stats, top rows, column info
  data_query      — filter/query a CSV/Excel with a plain English question
  image_describe  — describe what's in an image file (using screen OCR)

Requires:
  uv pip install pymupdf python-docx pandas openpyxl pillow pytesseract

Tamil+English OCR support with Tesseract installed.
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from zora.tools.base_tool import BaseTool

logger = logging.getLogger(__name__)


def _safe_path(workspace: str, rel: str) -> Path:
    ws = Path(workspace).resolve()
    # Support absolute paths explicitly supplied by user
    if Path(rel).is_absolute():
        return Path(rel).resolve()
    candidate = (ws / rel).resolve()
    # Enforce workspace containment for relative paths
    try:
        candidate.relative_to(ws)
    except ValueError:
        raise ValueError(f"Path '{rel}' is outside the workspace.")
    return candidate


# ═══════════════════════════════════════════════════════════════════════════════
# DOC READ
# ═══════════════════════════════════════════════════════════════════════════════

class DocReadTool(BaseTool):
    name        = "doc_read"
    description = (
        "Read and extract text from a document file: PDF, Word (.docx), or plain text (.txt, .md). "
        "Returns the full text content. Use this before summarizing or analyzing a document."
    )
    scope       = "documents"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Full path to the document file (PDF, DOCX, TXT, MD)",
            },
            "max_chars": {
                "type": "integer",
                "default": 8000,
                "description": "Max characters to return (default 8000). Use 0 for no limit.",
            },
            "page_range": {
                "type": "string",
                "default": "",
                "description": "For PDFs: page range like '1-5' or '3'. Omit for all pages.",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, max_chars: int = 8000, page_range: str = "") -> str:
        try:
            file_path = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[doc_read error] {exc}"
        if not file_path.exists():
            return f"[doc_read error] File not found: {path}"

        suffix = file_path.suffix.lower()
        loop = asyncio.get_event_loop()

        try:
            if suffix == ".pdf":
                text = await loop.run_in_executor(None, self._read_pdf, file_path, page_range)
            elif suffix in (".docx", ".doc"):
                text = await loop.run_in_executor(None, self._read_docx, file_path)
            elif suffix in (".txt", ".md", ".rst", ".csv", ".log", ".py", ".js", ".json"):
                text = file_path.read_text(encoding="utf-8", errors="replace")
            else:
                # Try reading as text
                try:
                    text = file_path.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    return f"[doc_read error] Unsupported file type: {suffix}"

            if not text.strip():
                return f"[doc_read] File is empty or has no extractable text: {path}"

            if max_chars > 0 and len(text) > max_chars:
                text = text[:max_chars] + f"\n\n[... truncated — {len(text)} total chars]"

            return f"[doc_read] {file_path.name} ({suffix})\n\n{text}"

        except ImportError as exc:
            return f"[doc_read error] Missing library: {exc}\nInstall: uv pip install pymupdf python-docx"
        except Exception as exc:
            return f"[doc_read error] {exc}"

    @staticmethod
    def _read_pdf(path: Path, page_range: str = "") -> str:
        try:
            import fitz  # PyMuPDF
        except ImportError:
            raise ImportError("pymupdf not installed. Run: uv pip install pymupdf")

        doc = fitz.open(str(path))
        total_pages = len(doc)
        pages_to_read: List[int] = list(range(total_pages))

        if page_range:
            pages_to_read = []
            for part in page_range.split(","):
                part = part.strip()
                if "-" in part:
                    start, end = part.split("-", 1)
                    pages_to_read.extend(
                        range(int(start) - 1, min(int(end), total_pages))
                    )
                else:
                    pages_to_read.append(int(part) - 1)

        texts = []
        for i in pages_to_read:
            page = doc[i]
            texts.append(f"--- Page {i+1} ---\n{page.get_text()}")
        doc.close()
        return "\n\n".join(texts)

    @staticmethod
    def _read_docx(path: Path) -> str:
        try:
            from docx import Document
        except ImportError:
            raise ImportError("python-docx not installed. Run: uv pip install python-docx")

        doc = Document(str(path))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        return "\n\n".join(paragraphs)


# ═══════════════════════════════════════════════════════════════════════════════
# DOC SUMMARIZE
# ═══════════════════════════════════════════════════════════════════════════════

class DocSummarizeTool(BaseTool):
    name        = "doc_summarize"
    description = (
        "Read a document and return a concise summary with key points. "
        "Works with PDF, Word, and text files. "
        "Returns: summary, key points, word count."
    )
    scope       = "documents"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to the document file",
            },
            "summary_length": {
                "type": "string",
                "enum": ["brief", "normal", "detailed"],
                "default": "normal",
                "description": "How much detail in the summary",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir
        self._reader = DocReadTool(workspace_dir)

    async def run(self, path: str, summary_length: str = "normal") -> str:
        # Read the document first
        raw = await self._reader.run(path, max_chars=0)
        if raw.startswith("[doc_read error]"):
            return raw.replace("[doc_read error]", "[doc_summarize error]")

        # Extract text portion
        text = raw.split("\n\n", 1)[-1] if "\n\n" in raw else raw
        words = text.split()
        word_count = len(words)
        char_count = len(text)

        # Basic extractive summary — first sentences + length hint
        lines = [l.strip() for l in text.split("\n") if len(l.strip()) > 40]

        if summary_length == "brief":
            extract_lines = lines[:5]
        elif summary_length == "detailed":
            extract_lines = lines[:30]
        else:
            extract_lines = lines[:15]

        file_name = Path(path).name
        summary = "\n".join(extract_lines)
        return (
            f"[doc_summarize] {file_name}\n"
            f"Words: {word_count:,}  |  Chars: {char_count:,}\n\n"
            f"=== CONTENT EXTRACT ===\n{summary}\n"
            f"\n[Full text available via doc_read]"
        )


# ═══════════════════════════════════════════════════════════════════════════════
# DATA ANALYZE
# ═══════════════════════════════════════════════════════════════════════════════

class DataAnalyzeTool(BaseTool):
    name        = "data_analyze"
    description = (
        "Analyze a CSV or Excel file. Returns: column names, data types, "
        "row count, statistics (min/max/mean/median), and sample rows. "
        "Perfect for understanding a dataset before querying it."
    )
    scope       = "data"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to CSV or Excel (.xlsx/.xls) file",
            },
            "sample_rows": {
                "type": "integer",
                "default": 5,
                "description": "Number of sample rows to show (default 5)",
            },
            "sheet": {
                "type": "string",
                "default": "",
                "description": "Sheet name for Excel files (default = first sheet)",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, sample_rows: int = 5, sheet: str = "") -> str:
        try:
            file_path = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[data_analyze error] {exc}"
        if not file_path.exists():
            return f"[data_analyze error] File not found: {path}"

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None, self._analyze, file_path, sample_rows, sheet
            )
            return result
        except ImportError:
            return "[data_analyze error] Install: uv pip install pandas openpyxl"
        except Exception as exc:
            return f"[data_analyze error] {exc}"

    @staticmethod
    def _analyze(file_path: Path, sample_rows: int, sheet: str) -> str:
        try:
            import pandas as pd
        except ImportError:
            raise ImportError("pandas not installed. Run: uv pip install pandas openpyxl")

        suffix = file_path.suffix.lower()
        if suffix in (".xlsx", ".xls", ".xlsm"):
            df = pd.read_excel(str(file_path), sheet_name=sheet or 0)
        elif suffix == ".csv":
            # Try UTF-8 first, then latin1
            try:
                df = pd.read_csv(str(file_path), encoding="utf-8")
            except UnicodeDecodeError:
                df = pd.read_csv(str(file_path), encoding="latin1")
        else:
            df = pd.read_csv(str(file_path))

        rows, cols = df.shape
        col_info = []
        for col in df.columns:
            dtype = str(df[col].dtype)
            null_count = int(df[col].isna().sum())
            unique_count = int(df[col].nunique())
            col_info.append(f"  {col} ({dtype}) — {unique_count} unique, {null_count} nulls")

        # Numeric stats
        numeric_df = df.select_dtypes(include="number")
        stats_lines = []
        if not numeric_df.empty:
            desc = numeric_df.describe().round(2)
            for col in numeric_df.columns:
                s = desc[col]
                stats_lines.append(
                    f"  {col}: min={s['min']}, max={s['max']}, "
                    f"mean={s['mean']:.2f}, median={desc.loc['50%', col]:.2f}"
                )

        sample = df.head(sample_rows).to_string(index=False)

        result = (
            f"[data_analyze] {file_path.name}\n"
            f"Rows: {rows:,}  |  Columns: {cols}\n\n"
            f"=== COLUMNS ===\n" + "\n".join(col_info) + "\n\n"
        )
        if stats_lines:
            result += "=== NUMERIC STATS ===\n" + "\n".join(stats_lines) + "\n\n"
        result += f"=== SAMPLE ({sample_rows} rows) ===\n{sample}"
        return result


# ═══════════════════════════════════════════════════════════════════════════════
# DATA QUERY
# ═══════════════════════════════════════════════════════════════════════════════

class DataQueryTool(BaseTool):
    name        = "data_query"
    description = (
        "Query a CSV or Excel file using Python pandas code. "
        "Describe what you want: filter rows, calculate totals, find top N, group by. "
        "The 'query' parameter accepts pandas code that works on a dataframe called 'df'. "
        "Example query: \"df[df['sales'] > 1000].head(10)\""
    )
    scope       = "data"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to CSV or Excel file",
            },
            "query": {
                "type": "string",
                "description": "Pandas code to run on 'df'. Example: df.groupby('category')['sales'].sum()",
            },
            "sheet": {
                "type": "string",
                "default": "",
                "description": "Sheet name for Excel files",
            },
        },
        "required": ["path", "query"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, query: str, sheet: str = "") -> str:
        try:
            file_path = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[data_query error] {exc}"
        if not file_path.exists():
            return f"[data_query error] File not found: {path}"

        loop = asyncio.get_event_loop()
        try:
            result = await loop.run_in_executor(
                None, self._query, file_path, query, sheet
            )
            return result
        except ImportError:
            return "[data_query error] Install: uv pip install pandas openpyxl"
        except Exception as exc:
            return f"[data_query error] {exc}"

    @staticmethod
    def _query(file_path: Path, query_code: str, sheet: str) -> str:
        import re as _re, io
        from contextlib import redirect_stdout

        # Security check — block dangerous patterns
        _BLOCKED = [
            r"\bimport\b", r"\b__import__\b", r"\bexec\b", r"\beval\b",
            r"\bopen\b", r"\bos\b", r"\bsys\b", r"\bsubprocess\b",
            r"\bshutil\b", r"\bsocket\b", r"\burllib\b", r"\brequests\b",
        ]
        for pat in _BLOCKED:
            if _re.search(pat, query_code, _re.IGNORECASE):
                return f"[data_query error] Blocked pattern: '{pat}' is not allowed in queries."

        query_code = query_code.strip()
        if not query_code:
            return "[data_query] No query provided."

        try:
            import pandas as pd
        except ImportError:
            raise ImportError("pandas not installed.")

        suffix = file_path.suffix.lower()
        if suffix in (".xlsx", ".xls", ".xlsm"):
            df = pd.read_excel(str(file_path), sheet_name=sheet or 0)
        else:
            try:
                df = pd.read_csv(str(file_path), encoding="utf-8")
            except UnicodeDecodeError:
                df = pd.read_csv(str(file_path), encoding="latin1")

        # Safe execution environment — only pandas/numpy available
        import numpy as np
        stdout_buf = io.StringIO()
        safe_globals = {
            "__builtins__": {"len": len, "str": str, "int": int, "float": float,
                             "list": list, "dict": dict, "print": print, "range": range,
                             "sum": sum, "min": min, "max": max, "abs": abs, "round": round},
            "df": df,
            "pd": pd,
            "np": np,
        }

        # Try eval first (expression), fall back to exec (statement with print())
        result = None
        stdout_out = ""
        try:
            with redirect_stdout(stdout_buf):
                result = eval(query_code, safe_globals)  # noqa: S307
            stdout_out = stdout_buf.getvalue()
        except SyntaxError:
            # It's a statement — use exec and capture stdout
            stdout_buf = io.StringIO()
            with redirect_stdout(stdout_buf):
                exec(query_code, safe_globals)  # noqa: S102
            stdout_out = stdout_buf.getvalue()
            result = None

        # Prefer captured stdout (e.g. from print()), then eval result
        if stdout_out.strip():
            return f"[data_query]\n{stdout_out.strip()}"

        if isinstance(result, pd.DataFrame):
            if len(result) > 50:
                out = result.head(50).to_string(index=False)
                return f"[data_query] {len(result)} rows (showing first 50):\n{out}"
            return f"[data_query]\n{result.to_string(index=False)}"
        elif isinstance(result, pd.Series):
            return f"[data_query]\n{result.to_string()}"
        elif result is not None:
            return f"[data_query] Result: {result}"
        else:
            return "[data_query] Query ran with no output. Use print() to show results."


# ═══════════════════════════════════════════════════════════════════════════════
# IMAGE DESCRIBE
# ═══════════════════════════════════════════════════════════════════════════════

class ImageDescribeTool(BaseTool):
    name        = "image_describe"
    description = (
        "Extract and return all text visible in an image file (PNG, JPG, etc.) "
        "using OCR. Supports English and Tamil. "
        "Useful for reading screenshots, scanned documents, photos of text."
    )
    scope       = "documents"
    parameters  = {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description": "Path to image file (PNG, JPG, JPEG, BMP, TIFF)",
            },
            "lang": {
                "type": "string",
                "default": "eng+tam",
                "description": "OCR language: 'eng', 'tam', or 'eng+tam' for both",
            },
        },
        "required": ["path"],
    }

    def __init__(self, workspace_dir: str) -> None:
        self._workspace = workspace_dir

    async def run(self, path: str, lang: str = "eng+tam") -> str:
        try:
            file_path = _safe_path(self._workspace, path)
        except ValueError as exc:
            return f"[image_describe error] {exc}"
        if not file_path.exists():
            return f"[image_describe error] File not found: {path}"

        loop = asyncio.get_event_loop()
        try:
            text = await loop.run_in_executor(None, self._ocr, file_path, lang)
            if not text.strip():
                return f"[image_describe] No text found in {file_path.name}"
            return f"[image_describe] {file_path.name}:\n\n{text}"
        except ImportError as exc:
            return (
                f"[image_describe error] {exc}\n"
                "Install: uv pip install pytesseract pillow\n"
                "Also install Tesseract: https://github.com/UB-Mannheim/tesseract/wiki"
            )
        except Exception as exc:
            return f"[image_describe error] {exc}"

    @staticmethod
    def _ocr(file_path: Path, lang: str) -> str:
        try:
            import pytesseract
            from PIL import Image
        except ImportError:
            raise ImportError("pytesseract or pillow not installed.")

        img = Image.open(str(file_path))
        # Try requested lang, fall back to eng if Tamil data not installed
        try:
            return pytesseract.image_to_string(img, lang=lang)
        except pytesseract.TesseractError:
            return pytesseract.image_to_string(img, lang="eng")
