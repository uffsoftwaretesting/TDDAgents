from __future__ import annotations

import io
import logging
import math
import posixpath
import struct
import zipfile
from dataclasses import dataclass, field

from app.tools.bash_tool.path_validation import contains_path_traversal

logger = logging.getLogger("TDDOrchestrator.Plugins")

MAX_FILE_SIZE = 512 * 1024 * 1024
MAX_TOTAL_SIZE = 1024 * 1024 * 1024
MAX_FILE_COUNT = 100000
MAX_COMPRESSION_RATIO = 50
MIN_COMPRESSION_RATIO = 0.5

_EOCD_SIGNATURE = 0x06054B50
_CENTRAL_SIGNATURE = 0x02014B50


@dataclass
class ZipValidationState:
    file_count: int = 0
    total_uncompressed_size: int = 0
    compressed_size: int = 0
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class FileValidationResult:
    is_valid: bool
    error: str | None = None


def _js_round(value: float) -> int:
    return math.floor(value + 0.5)


def is_path_safe(file_path: str) -> bool:
    if contains_path_traversal(file_path):
        return False
    return not posixpath.isabs(posixpath.normpath(file_path))


def validate_zip_file(name: str, original_size: int | None, state: ZipValidationState) -> FileValidationResult:
    state.file_count += 1
    error: str | None = None
    if state.file_count > MAX_FILE_COUNT:
        error = f"Archive contains too many files: {state.file_count} (max: {MAX_FILE_COUNT})"
    if not is_path_safe(name):
        error = f'Unsafe file path detected: "{name}". Path traversal or absolute paths are not allowed.'
    file_size = original_size or 0
    if file_size > MAX_FILE_SIZE:
        error = (
            f'File "{name}" is too large: {_js_round(file_size / 1024 / 1024)}MB '
            f"(max: {_js_round(MAX_FILE_SIZE / 1024 / 1024)}MB)"
        )
    state.total_uncompressed_size += file_size
    if state.total_uncompressed_size > MAX_TOTAL_SIZE:
        error = (
            f"Archive total size is too large: {_js_round(state.total_uncompressed_size / 1024 / 1024)}MB "
            f"(max: {_js_round(MAX_TOTAL_SIZE / 1024 / 1024)}MB)"
        )
    if state.compressed_size:
        current_ratio = state.total_uncompressed_size / state.compressed_size
    else:
        current_ratio = math.inf if state.total_uncompressed_size else math.nan
    if current_ratio > MAX_COMPRESSION_RATIO:
        error = (
            f"Suspicious compression ratio detected: {current_ratio:.1f}:1 "
            f"(max: {MAX_COMPRESSION_RATIO}:1). This may be a zip bomb."
        )
    return FileValidationResult(is_valid=False, error=error) if error else FileValidationResult(is_valid=True)


async def unzip_file(zip_data: bytes) -> dict[str, bytes]:
    state = ZipValidationState(compressed_size=len(zip_data))
    result: dict[str, bytes] = {}
    with zipfile.ZipFile(io.BytesIO(zip_data)) as archive:
        for info in archive.infolist():
            validation = validate_zip_file(info.filename, info.file_size, state)
            if not validation.is_valid:
                raise ValueError(validation.error)
            result[info.filename] = b"" if info.filename.endswith("/") else archive.read(info)
    logger.debug(
        "Zip extraction completed: %d files, %dKB uncompressed",
        state.file_count,
        _js_round(state.total_uncompressed_size / 1024),
    )
    return result


def parse_zip_modes(data: bytes) -> dict[str, int]:
    modes: dict[str, int] = {}
    min_eocd = max(0, len(data) - 22 - 0xFFFF)
    eocd = -1
    for i in range(len(data) - 22, min_eocd - 1, -1):
        if struct.unpack_from("<I", data, i)[0] == _EOCD_SIGNATURE:
            eocd = i
            break
    if eocd < 0:
        return modes
    entry_count = struct.unpack_from("<H", data, eocd + 10)[0]
    offset = struct.unpack_from("<I", data, eocd + 16)[0]
    for _ in range(entry_count):
        if offset + 46 > len(data) or struct.unpack_from("<I", data, offset)[0] != _CENTRAL_SIGNATURE:
            break
        version_made_by = struct.unpack_from("<H", data, offset + 4)[0]
        name_len, extra_len, comment_len = struct.unpack_from("<HHH", data, offset + 28)
        external_attr = struct.unpack_from("<I", data, offset + 38)[0]
        name = data[offset + 46:offset + 46 + name_len].decode("utf-8", errors="replace")
        if version_made_by >> 8 == 3:
            mode = (external_attr >> 16) & 0xFFFF
            if mode:
                modes[name] = mode
        offset += 46 + name_len + extra_len + comment_len
    return modes


async def read_and_unzip_file(file_path: str) -> dict[str, bytes]:
    try:
        with open(file_path, "rb") as handle:
            zip_data = handle.read()
        return await unzip_file(zip_data)
    except FileNotFoundError:
        raise
    except Exception as exc:
        raise RuntimeError(f"Failed to read or unzip file: {exc}") from exc


__all__ = [
    "MAX_COMPRESSION_RATIO",
    "MAX_FILE_COUNT",
    "MAX_FILE_SIZE",
    "MAX_TOTAL_SIZE",
    "MIN_COMPRESSION_RATIO",
    "FileValidationResult",
    "ZipValidationState",
    "is_path_safe",
    "parse_zip_modes",
    "read_and_unzip_file",
    "unzip_file",
    "validate_zip_file",
]
