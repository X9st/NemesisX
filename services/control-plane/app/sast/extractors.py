"""Tree-sitter SAST extractor dispatch for Python, Go, Java and TypeScript."""

from __future__ import annotations

from app.sast.base import EXTENSION_LANGUAGE, _Extraction
from app.sast.extractors_javaweb import _extract_java, _extract_typescript
from app.sast.extractors_pygo import _extract_go, _extract_python


def extract_file(code: bytes, language_key: str, file_path: str) -> _Extraction:
    """Dispatch extraction for one source file."""
    if language_key == "python":
        return _extract_python(code, file_path)
    if language_key == "go":
        return _extract_go(code, file_path)
    if language_key == "java":
        return _extract_java(code, file_path)
    if language_key in {"typescript", "tsx"}:
        return _extract_typescript(code, file_path)
    return _Extraction(routes=[], hypotheses=[])


__all__ = ["EXTENSION_LANGUAGE", "extract_file"]
