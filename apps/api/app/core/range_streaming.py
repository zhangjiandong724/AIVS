from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import StreamingResponse

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def parse_single_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """
    严格按 RFC 9110 解析单段 HTTP Byte Range：
    - bytes=0-1023      -> (0, min(1023, file_size - 1))
    - bytes=1024-       -> (1024, file_size - 1)
    - bytes=-65536      -> (max(0, file_size - 65536), file_size - 1)
    解析非法或越界返回 None（由调用方返回 416 Range Not Satisfiable）。
    """
    if file_size <= 0:
        return None
    m = RANGE_RE.match(range_header.strip())
    if not m:
        return None

    start_s, end_s = m.group(1), m.group(2)
    if not start_s and not end_s:
        return None

    if not start_s:
        # Suffix byte range: bytes=-N
        suffix_len = int(end_s)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1
        return start, end

    start = int(start_s)
    if start >= file_size:
        return None

    if not end_s:
        end = file_size - 1
    else:
        end = min(int(end_s), file_size - 1)
        if end < start:
            return None

    return start, end


def _iter_file_range(file_path: Path, start: int, end: int, chunk_size: int) -> Iterator[bytes]:
    remaining = end - start + 1
    with file_path.open("rb") as fh:
        fh.seek(start)
        while remaining > 0:
            data = fh.read(min(chunk_size, remaining))
            if not data:
                break
            remaining -= len(data)
            yield data


def build_range_stream_response(
    request: Request,
    file_path: Path,
    *,
    mime_type: str,
    etag: str,
    chunk_size: int = 256 * 1024,
) -> Response:
    """构建支持 HEAD、GET 全量（200）、GET 分片（206）与越界保护（416）的流式媒体响应。"""
    file_size = file_path.stat().st_size
    base_headers = {
        "Accept-Ranges": "bytes",
        "ETag": f'"{etag}"',
        "Cache-Control": "private, max-age=3600",
    }

    range_header = request.headers.get("range")
    is_head = request.method.upper() == "HEAD"

    if not range_header:
        headers = {**base_headers, "Content-Length": str(file_size)}
        if is_head:
            return Response(status_code=200, headers=headers, media_type=mime_type)
        return StreamingResponse(
            _iter_file_range(file_path, 0, file_size - 1, chunk_size),
            status_code=200,
            headers=headers,
            media_type=mime_type,
        )

    parsed = parse_single_byte_range(range_header, file_size)
    if parsed is None:
        return Response(
            status_code=416,
            headers={**base_headers, "Content-Range": f"bytes */{file_size}"},
        )

    start, end = parsed
    content_length = end - start + 1
    headers = {
        **base_headers,
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Content-Length": str(content_length),
    }

    if is_head:
        return Response(status_code=206, headers=headers, media_type=mime_type)

    return StreamingResponse(
        _iter_file_range(file_path, start, end, chunk_size),
        status_code=206,
        headers=headers,
        media_type=mime_type,
    )
