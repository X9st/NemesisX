"""Skill import parsers: Markdown frontmatter and safe ZIP archives."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath

import yaml

from app.core.config import get_settings
from app.core.errors import BadRequestError

MAX_SKILL_MD_BYTES = 512 * 1024
MAX_TAGS = 20
MAX_TAG_LENGTH = 40
MAX_REFERENCE_FILES = 50
_EXCERPT_EXTENSIONS = {
    ".md",
    ".txt",
    ".py",
    ".sh",
    ".go",
    ".js",
    ".ts",
    ".tsx",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".ini",
    ".conf",
    ".sql",
    ".html",
    ".xml",
}
_IGNORED_NAMES = {".DS_Store", "Thumbs.db"}
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True, slots=True)
class ParsedSkill:
    """Normalized skill payload produced by an importer."""

    name: str
    description: str
    content: str
    tags: tuple[str, ...]


def _clean_tags(raw: object) -> tuple[str, ...]:
    values: list[str] = []
    if isinstance(raw, list):
        values = [str(item) for item in raw if item is not None]
    elif isinstance(raw, str):
        values = re.split(r"[,，;；]", raw)
    cleaned: list[str] = []
    for value in values:
        tag = value.strip().lstrip("#").strip()
        if not tag:
            continue
        tag = tag[:MAX_TAG_LENGTH]
        if tag not in cleaned:
            cleaned.append(tag)
        if len(cleaned) >= MAX_TAGS:
            break
    return tuple(cleaned)


def _split_frontmatter(text: str) -> tuple[dict[str, object], str]:
    """Return (frontmatter mapping, markdown body) without raising on plain md."""
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    if normalized.startswith("\ufeff"):
        normalized = normalized[1:]
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        return {}, normalized.strip()
    closing = None
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            closing = index
            break
    if closing is None:
        return {}, normalized.strip()
    raw_yaml = "\n".join(lines[1:closing])
    body = "\n".join(lines[closing + 1 :]).strip()
    if not raw_yaml.strip():
        return {}, body
    try:
        parsed = yaml.safe_load(raw_yaml)
    except yaml.YAMLError as exc:
        raise BadRequestError(f"技能 Frontmatter YAML 解析失败：{exc}") from exc
    if parsed is None:
        return {}, body
    if not isinstance(parsed, dict):
        raise BadRequestError("技能 Frontmatter 必须是 YAML 对象")
    return parsed, body


def _fallback_description(content: str) -> str:
    for line in content.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("---"):
            continue
        stripped = re.sub(r"^[-*+]\s+", "", stripped)
        return stripped[:300]
    return ""


def parse_skill_markdown(
    raw: str | bytes, *, filename: str, fallback_name: str | None = None
) -> ParsedSkill:
    """Parse a single Markdown skill file with optional YAML frontmatter."""
    if isinstance(raw, bytes):
        if len(raw) > MAX_SKILL_MD_BYTES:
            raise BadRequestError(
                f"技能 Markdown 超过大小限制（{MAX_SKILL_MD_BYTES // 1024} KB）"
            )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise BadRequestError("技能 Markdown 必须为 UTF-8 编码") from exc
    else:
        text = raw
    frontmatter, body = _split_frontmatter(text)
    raw_name = frontmatter.get("name")
    name = str(raw_name).strip() if raw_name is not None else ""
    if not name:
        name = (fallback_name or "").strip() or PurePosixPath(filename).stem
    if not name:
        raise BadRequestError("技能缺少名称（frontmatter.name 或文件名）")
    raw_description = frontmatter.get("description")
    description = (
        str(raw_description).strip() if raw_description is not None else ""
    ) or _fallback_description(body)
    tags = _clean_tags(frontmatter.get("tags") or frontmatter.get("keywords"))
    content = body or description or name
    return ParsedSkill(
        name=name[:160],
        description=description[:4000],
        content=content[:200_000],
        tags=tags,
    )


def _validate_zip_name(raw_name: str) -> PurePosixPath:
    if "\x00" in raw_name:
        raise BadRequestError("压缩包包含非法文件名（空字节）")
    unified = raw_name.replace("\\", "/")
    if not unified or unified.startswith("/") or _DRIVE_PREFIX_RE.match(unified):
        raise BadRequestError(f"压缩包包含不安全的绝对路径：{raw_name}")
    parts = [part for part in unified.split("/") if part not in {"", "."}]
    if any(part == ".." for part in parts):
        raise BadRequestError(f"压缩包包含路径穿越条目：{raw_name}")
    if not parts:
        raise BadRequestError("压缩包包含空路径条目")
    return PurePosixPath(*parts)


def _is_ignored(path: PurePosixPath) -> bool:
    return (
        path.name in _IGNORED_NAMES
        or path.name.startswith("._")
        or "__MACOSX" in path.parts
    )


def _format_size(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _reference_summary(path: PurePosixPath, data: bytes, size: int) -> str:
    line = f"- `{path}`（{_format_size(size)}）"
    if path.suffix.lower() in _EXCERPT_EXTENSIONS and data:
        try:
            text = data[:2048].decode("utf-8-sig")
        except UnicodeDecodeError:
            return line
        excerpt_lines = [
            item.strip()
            for item in text.splitlines()
            if item.strip() and not item.strip().startswith("```")
        ]
        excerpt = " ".join(excerpt_lines)
        excerpt = re.sub(r"\s+", " ", excerpt).strip()
        if excerpt:
            if len(excerpt) > 120:
                excerpt = excerpt[:120].rstrip() + "…"
            line = f"{line} — {excerpt}"
    return line


def parse_skill_zip(
    data: bytes,
    *,
    filename: str,
    max_uncompressed_bytes: int | None = None,
    max_files: int | None = None,
) -> ParsedSkill:
    """Extract SKILL.md (root or one-level directory) and reference summaries."""
    settings = get_settings()
    uncompressed_limit = (
        max_uncompressed_bytes
        if max_uncompressed_bytes is not None
        else settings.skill_zip_max_uncompressed_bytes
    )
    file_limit = max_files if max_files is not None else settings.skill_zip_max_files
    if not data:
        raise BadRequestError("压缩包为空")
    if len(data) > settings.skill_import_max_bytes:
        raise BadRequestError(
            f"技能包超过大小限制（{settings.skill_import_max_bytes // (1024 * 1024)} MB）"
        )
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise BadRequestError("上传的文件不是有效的 ZIP 压缩包") from exc

    with archive:
        infos = archive.infolist()
        file_infos: list[tuple[zipfile.ZipInfo, PurePosixPath]] = []
        total_uncompressed = 0
        for info in infos:
            if info.is_dir():
                _validate_zip_name(info.filename)
                continue
            path = _validate_zip_name(info.filename)
            mode = (info.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise BadRequestError(f"压缩包不允许包含符号链接：{info.filename}")
            total_uncompressed += max(0, int(info.file_size))
            file_infos.append((info, path))
        if len(file_infos) > file_limit:
            raise BadRequestError(f"压缩包内文件数量超过上限（{file_limit}）")
        if total_uncompressed > uncompressed_limit:
            raise BadRequestError(
                f"压缩包解压后总大小超过限制（{uncompressed_limit // (1024 * 1024)} MB）"
            )

        candidates: list[tuple[int, str, zipfile.ZipInfo, PurePosixPath]] = []
        for info, path in file_infos:
            if path.name.lower() == "skill.md" and len(path.parts) <= 2:
                candidates.append((len(path.parts), path.as_posix(), info, path))
        if not candidates:
            raise BadRequestError(
                "技能包中未找到 SKILL.md（需位于压缩包根目录或一级目录下）"
            )
        candidates.sort(key=lambda item: (item[0], item[1]))
        _depth, _posix, skill_info, skill_path = candidates[0]
        if int(skill_info.file_size) > MAX_SKILL_MD_BYTES:
            raise BadRequestError(
                f"SKILL.md 超过大小限制（{MAX_SKILL_MD_BYTES // 1024} KB）"
            )
        try:
            with archive.open(skill_info) as handle:
                skill_bytes = handle.read(MAX_SKILL_MD_BYTES + 1)
        except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
            raise BadRequestError(f"读取 SKILL.md 失败：{exc}") from exc
        if len(skill_bytes) > MAX_SKILL_MD_BYTES:
            raise BadRequestError(
                f"SKILL.md 超过大小限制（{MAX_SKILL_MD_BYTES // 1024} KB）"
            )

        fallback_name = PurePosixPath(filename).stem
        if len(skill_path.parts) == 2 and skill_path.parts[0]:
            fallback_name = skill_path.parts[0]
        parsed = parse_skill_markdown(
            skill_bytes, filename="SKILL.md", fallback_name=fallback_name
        )

        references: list[str] = []
        for info, path in sorted(file_infos, key=lambda item: item[1].as_posix()):
            if info is skill_info or _is_ignored(path):
                continue
            if path.name.lower() == "skill.md":
                continue
            if len(references) >= MAX_REFERENCE_FILES:
                break
            try:
                with archive.open(info) as handle:
                    excerpt_data = handle.read(min(2048, max(0, int(info.file_size)) or 1))
            except (zipfile.BadZipFile, RuntimeError, OSError):
                excerpt_data = b""
            references.append(
                _reference_summary(path, excerpt_data, max(0, int(info.file_size)))
            )

    content = parsed.content
    if references:
        content = (
            f"{content}\n\n## 参考文件摘要\n\n"
            + "\n".join(references[:MAX_REFERENCE_FILES])
        )[:200_000]
    return ParsedSkill(
        name=parsed.name,
        description=parsed.description,
        content=content,
        tags=parsed.tags,
    )
