"""A bounded static HTTP application, independent of networking."""

import hashlib
import mimetypes
import os
import re
from datetime import timezone
from email.utils import formatdate, parsedate_to_datetime
from pathlib import Path

from .access import permitted
from .http import Limits, Response
from .urls import decoded_path, target_parts


def range_number(value, maximum):
    """Clamp an arbitrarily long decimal range field before converting it to an integer."""
    value = value.lstrip("0") or "0"
    ceiling = str(maximum)
    if len(value) > len(ceiling) or (len(value) == len(ceiling) and value >= ceiling):
        return maximum
    return int(value)


class StaticSite:
    def __init__(
        self,
        root,
        *,
        limits=Limits(),
        index="index.html",
        cache_control="public, max-age=60",
    ):
        """Resolve the public root and configure index files and response limits."""
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("Static root must be a directory")
        if Path(index).name != index:
            raise ValueError("Index must be a filename")
        self.limits, self.index, self.cache_control = limits, index, cache_control

    def __call__(self, request):
        """Serve a public file with conditional-request and byte-range support."""
        request.validate(self.limits)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return Response(405, [("Allow", "GET, HEAD, OPTIONS")])
        if request.method == "OPTIONS":
            return Response(204, [("Allow", "GET, HEAD, OPTIONS")])
        try:
            path = decoded_path(request.target)
        except (ValueError, UnicodeError):
            return Response.text(400, "Invalid URL path")
        segments = path.split("/")
        # Deny dot files, explicit traversal and Windows filesystem aliases.
        if any(
            part.startswith(".")
            or part.lower() == "state"
            or ":" in part
            or part.endswith((" ", "."))
            for part in segments
            if part
        ):
            return Response.text(403, "Forbidden")
        file = (self.root / path.lstrip("/")).resolve()
        if not file.is_relative_to(self.root):
            return Response.text(403, "Forbidden")
        if file.is_dir():
            raw, query = target_parts(request.target)
            if not raw.endswith("/"):
                return Response(
                    308, [("Location", raw + "/" + ("?" + query if query else ""))]
                )
            file = (file / self.index).resolve()
            if not file.is_relative_to(self.root):
                return Response.text(403, "Forbidden")
        if (
            any(
                part.startswith(".") or part.lower() == "state"
                for part in file.relative_to(self.root).parts
            )
            or file.name.lower().endswith(".allowed")
            or not permitted(file, self.root, request.remote_identity)
        ):
            return Response.text(403, "Forbidden")
        try:
            if not file.is_file():
                return Response.text(404, "Not found")
            with file.open("rb") as stream:
                stat = os.fstat(stream.fileno())
                return self._serve_file(request, file, stream, stat)
        except OSError:
            return Response.text(404, "Not found")

    def _serve_file(self, request, file, stream, stat):
        """Hash a file in bounded memory and read only the requested representation bytes."""
        size = stat.st_size
        etag = '"' + hashlib.file_digest(stream, "sha256").hexdigest() + '"'
        mime = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
        if mime.startswith("text/") or mime in (
            "application/javascript",
            "application/json",
        ):
            mime += "; charset=utf-8"
        headers = [
            ("Content-Type", mime),
            ("ETag", etag),
            ("Last-Modified", formatdate(stat.st_mtime, usegmt=True)),
            (
                "Cache-Control",
                "private, no-store"
                if request.remote_identity is not None
                else self.cache_control,
            ),
            ("Accept-Ranges", "bytes"),
            ("X-Content-Type-Options", "nosniff"),
        ]
        match = request.header("If-None-Match")
        modified = request.header("If-Modified-Since")
        unchanged = False
        if match is not None:
            unchanged = any(
                item.strip().removeprefix("W/") in ("*", etag)
                for item in match.split(",")
            )
        elif modified:
            try:
                date = parsedate_to_datetime(modified)
                unchanged = (
                    int(stat.st_mtime)
                    <= date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp()
                )
            except (ValueError, TypeError, OverflowError):
                pass
        if unchanged:
            return Response(304, headers)
        status, start, end = 200, 0, size - 1
        byte_range = request.header("Range") if request.method == "GET" else None
        if_range = request.header("If-Range")
        if byte_range and if_range and if_range != etag:
            try:
                if int(stat.st_mtime) > parsedate_to_datetime(if_range).timestamp():
                    byte_range = None
            except (ValueError, TypeError, OverflowError):
                byte_range = None
        if byte_range:
            match = re.fullmatch(r"bytes=(\d*)-(\d*)", byte_range)
            # Unsupported/malformed/multiple ranges are ignored per HTTP semantics.
            if match and any(match.groups()):
                first, last = match.groups()
                # Clamp decimal fields before conversion, including numbers longer
                # than Python's integer-string safety limit.
                first_value = range_number(first, size)
                last_value = range_number(last, size)
                start = first_value if first else max(0, size - last_value)
                end = min(last_value, size - 1) if first and last else size - 1
                if start > end or start >= size or (not first and last_value == 0):
                    return Response(
                        416, headers + [("Content-Range", f"bytes */{size}")]
                    )
                headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
                status = 206
        length = max(0, end - start + 1)
        if request.method == "HEAD":
            return Response(status, headers + [("Content-Length", str(length))])
        if length > self.limits.response_body:
            return Response.text(413, "File exceeds response limit")
        stream.seek(start)
        body = stream.read(length)
        if (
            len(body) != length
            or os.fstat(stream.fileno()).st_mtime_ns != stat.st_mtime_ns
        ):
            return Response.text(503, "File changed during request; try again")
        headers.append(("Content-Length", str(length)))
        return Response(status, headers, body)
