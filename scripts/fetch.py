#!/usr/bin/env python3
"""Search arXiv metadata or safely fetch one arXiv source package."""

from __future__ import annotations

import argparse
import gzip
import ipaddress
import json
import re
import shutil
import stat
import sys
import tarfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO, Callable

try:
    from defusedxml.ElementTree import fromstring as safe_xml_fromstring
except ImportError as exc:  # pragma: no cover
    raise RuntimeError(
        "defusedxml is required; install it with `python -m pip install -r requirements.txt`"
    ) from exc

from _common import (
    atomic_write_json,
    canonical_json,
    is_macos_metadata_path,
    sha256_bytes,
    sha256_file,
    utc_now,
    utc_path_stamp,
    validate_arxiv_id,
)


API_URL = "https://export.arxiv.org/api/query"
USER_AGENT = "stella-meta-teaching-harness/1.0"
ALLOWED_REQUEST_HOSTS = {"arxiv.org", "export.arxiv.org"}
PACING_STATE_NAME = ".arxiv-pacing.json"
DEFAULT_REQUEST_INTERVAL_SECONDS = 3.0
ATOM = "http://www.w3.org/2005/Atom"
ARXIV = "http://arxiv.org/schemas/atom"
OPENSEARCH = "http://a9.com/-/spec/opensearch/1.1/"
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_FILES = 2_000
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_SEARCH_RETRIES = 3
DEFAULT_SOURCE_RETRIES = 3
RETRYABLE_HTTP_STATUS = {429, 500, 502, 503, 504}
VERSIONED_ARXIV_ID_RE = re.compile(r"v\d+$")


def tag(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def compact(text: str | None) -> str:
    return " ".join((text or "").split())


def validate_request_url(url: str) -> str:
    split = urllib.parse.urlsplit(url)
    if split.scheme not in {"http", "https"}:
        raise ValueError(f"request URL must use http or https: {url!r}")
    host = (split.hostname or "").lower().rstrip(".")
    if not host:
        raise ValueError(f"request URL has no host: {url!r}")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None and not address.is_global:
        raise ValueError(f"request URL host is a loopback, private, or reserved address: {host!r}")
    if host not in ALLOWED_REQUEST_HOSTS:
        raise ValueError(f"request URL host is outside the arXiv allowlist: {host!r}")
    return url


class ValidatingRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_request_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(ValidatingRedirectHandler)


def parse_atom(payload: bytes) -> dict[str, Any]:
    root = safe_xml_fromstring(payload)
    results: list[dict[str, Any]] = []
    for entry in root.findall(tag(ATOM, "entry")):
        entry_id = compact(entry.findtext(tag(ATOM, "id"))).rsplit("/", 1)[-1]
        authors = [
            compact(author.findtext(tag(ATOM, "name")))
            for author in entry.findall(tag(ATOM, "author"))
            if compact(author.findtext(tag(ATOM, "name")))
        ]
        categories = [
            item.attrib["term"]
            for item in entry.findall(tag(ATOM, "category"))
            if item.attrib.get("term")
        ]
        links: dict[str, str] = {}
        for link in entry.findall(tag(ATOM, "link")):
            href = compact(link.attrib.get("href"))
            if link.attrib.get("title") == "pdf" and href:
                links["pdf"] = href
            elif link.attrib.get("rel") == "alternate" and href:
                links["abs"] = href
        primary = entry.find(tag(ARXIV, "primary_category"))
        results.append(
            {
                "arxiv_id": entry_id,
                "title": compact(entry.findtext(tag(ATOM, "title"))),
                "abstract": compact(entry.findtext(tag(ATOM, "summary"))),
                "authors": authors,
                "categories": categories,
                "primary_category": primary.attrib.get("term", "") if primary is not None else "",
                "published_at": compact(entry.findtext(tag(ATOM, "published"))),
                "updated_at": compact(entry.findtext(tag(ATOM, "updated"))),
                "links": links,
            }
        )
    return {
        "total": int(root.findtext(tag(OPENSEARCH, "totalResults")) or len(results)),
        "results": results,
    }


def request_bytes(url: str, *, timeout: int, max_bytes: int) -> tuple[bytes, str, str]:
    validate_request_url(url)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with OPENER.open(request, timeout=timeout) as response:
        final_url = response.geturl()
        validate_request_url(final_url)
        content_type = response.headers.get("Content-Type", "")
        chunks: list[bytes] = []
        size = 0
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            size += len(chunk)
            if size > max_bytes:
                raise ValueError(f"download exceeds maximum size of {max_bytes} bytes")
            chunks.append(chunk)
    return b"".join(chunks), final_url, content_type


def is_retryable_http_error(exc: urllib.error.HTTPError) -> bool:
    return exc.code in RETRYABLE_HTTP_STATUS


def retry_delay(attempt: int) -> float:
    return min(3 * 2 ** (attempt - 1), 12)


def pace_arxiv_requests(state_path: Path, *, interval: float = DEFAULT_REQUEST_INTERVAL_SECONDS) -> None:
    """Cooperatively keep arXiv requests at least `interval` seconds apart across invocations."""
    last: float | None = None
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
        last = float(state["last_request_started_at"])
    except (OSError, ValueError, KeyError, TypeError):
        last = None
    current = time.time()
    if last is not None:
        remaining = interval - (current - last)
        if remaining > 0:
            time.sleep(remaining)
            current = time.time()
    state_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_json(state_path, {"last_request_started_at": current})


def request_search_bytes(
    url: str,
    *,
    timeout: int,
    retries: int = DEFAULT_SEARCH_RETRIES,
) -> tuple[bytes, str, str, list[dict[str, Any]]]:
    attempts = max(1, retries)
    records: list[dict[str, Any]] = []
    for attempt in range(1, attempts + 1):
        try:
            payload, final_url, content_type = request_bytes(
                url,
                timeout=timeout,
                max_bytes=10 * 1024 * 1024,
            )
            records.append(
                {
                    "attempt": attempt,
                    "status": "downloaded",
                    "final_url": final_url,
                    "content_type": content_type,
                }
            )
            return payload, final_url, content_type, records
        except urllib.error.HTTPError as exc:
            records.append(
                {
                    "attempt": attempt,
                    "status": "failed",
                    "error": f"HTTP {exc.code}: {exc.reason}",
                }
            )
            if not is_retryable_http_error(exc) or attempt == attempts:
                return b"", "", "", records
        except (OSError, urllib.error.URLError) as exc:
            records.append(
                {
                    "attempt": attempt,
                    "status": "failed",
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            if attempt == attempts:
                return b"", "", "", records
        time.sleep(retry_delay(attempt))
    raise RuntimeError("unreachable search retry state")


def request_source_bytes(
    url: str,
    *,
    timeout: int,
    max_bytes: int,
    retries: int = DEFAULT_SOURCE_RETRIES,
    pace: Callable[[], None] | None = None,
) -> tuple[bytes | None, str, str, list[dict[str, str]]]:
    attempts = max(1, retries)
    records: list[dict[str, str]] = []
    for attempt in range(1, attempts + 1):
        if pace is not None:
            pace()
        try:
            payload, final_url, content_type = request_bytes(
                url,
                timeout=timeout,
                max_bytes=max_bytes,
            )
            records.append({"url": url, "status": "downloaded"})
            return payload, final_url, content_type, records
        except urllib.error.HTTPError as exc:
            records.append(
                {"url": url, "status": "failed", "error": f"HTTP {exc.code}: {exc.reason}"}
            )
            if not is_retryable_http_error(exc) or attempt == attempts:
                return None, "", "", records
        except (OSError, urllib.error.URLError) as exc:
            records.append(
                {"url": url, "status": "failed", "error": f"{type(exc).__name__}: {exc}"}
            )
            if attempt == attempts:
                return None, "", "", records
        time.sleep(retry_delay(attempt))
    raise RuntimeError("unreachable source retry state")


def arxiv_search(
    query: str,
    *,
    max_results: int,
    categories: list[str],
    date_from: str,
    date_to: str,
    timeout: int,
) -> dict[str, Any]:
    started_at = utc_now()
    phrase = query.replace('"', "").strip()
    if not phrase:
        raise ValueError("query must be non-empty")
    if not 1 <= max_results <= 100:
        raise ValueError("max-results must be between 1 and 100")
    terms = [f'all:"{phrase}"']
    selected_categories = [item.strip() for item in categories if item.strip()]
    if not selected_categories:
        raise ValueError("at least one category is required")
    if not DATE_RE.fullmatch(date_from) or not DATE_RE.fullmatch(date_to):
        raise ValueError("dates must use YYYY-MM-DD")
    if date_from > date_to:
        raise ValueError("date-from must not be later than date-to")
    start = date_from.replace("-", "") + "0000"
    end = date_to.replace("-", "") + "2359"
    terms.append(f"submittedDate:[{start} TO {end}]")
    category_query = " OR ".join(f"cat:{category}" for category in selected_categories)
    terms.append(f"({category_query})")
    params = {
        "search_query": " AND ".join(terms),
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    payload, final_url, content_type, attempts = request_search_bytes(url, timeout=timeout)
    if not payload:
        error = attempts[-1]["error"] if attempts else "arXiv search failed"
        return {
            "schema_version": 2,
            "status": "failed",
            "started_at": started_at,
            "finished_at": utc_now(),
            "query": query,
            "categories": selected_categories,
            "date_from": date_from,
            "date_to": date_to,
            "max_results": max_results,
            "request_url": url,
            "attempts": attempts,
            "error": error,
            "total": 0,
            "results": [],
        }
    try:
        parsed = parse_atom(payload)
    except (ET.ParseError, ValueError) as exc:
        return {
            "schema_version": 2,
            "status": "failed",
            "started_at": started_at,
            "finished_at": utc_now(),
            "query": query,
            "categories": selected_categories,
            "date_from": date_from,
            "date_to": date_to,
            "max_results": max_results,
            "request_url": final_url or url,
            "content_type": content_type,
            "attempts": attempts,
            "error": f"invalid arXiv Atom response: {exc}",
            "total": 0,
            "results": [],
        }
    return {
        "schema_version": 2,
        "status": "success",
        "started_at": started_at,
        "finished_at": utc_now(),
        "query": query,
        "categories": selected_categories,
        "date_from": date_from,
        "date_to": date_to,
        "max_results": max_results,
        "request_url": final_url,
        "content_type": content_type,
        "attempts": attempts,
        **parsed,
    }


def search_log_path(project_root: Path, request_record: dict[str, Any]) -> Path:
    digest = sha256_bytes(canonical_json(request_record).encode("utf-8"))[:10]
    return project_root / "logs" / "arxiv-search" / f"{utc_path_stamp()}-{digest}.json"


def search_project(
    project_root: Path,
    query: str,
    *,
    max_results: int,
    categories: list[str],
    date_from: str,
    date_to: str,
    timeout: int,
) -> dict[str, Any]:
    project_root = project_root.expanduser().resolve()
    if not (project_root / "project.json").is_file():
        raise ValueError("project-root must contain project.json")
    request_record = {
        "query": query,
        "categories": [item.strip() for item in categories if item.strip()],
        "date_from": date_from,
        "date_to": date_to,
        "max_results": max_results,
    }
    log_path = search_log_path(project_root, request_record)
    if log_path.exists():
        raise ValueError(f"refusing to overwrite search log: {log_path}")
    pace_arxiv_requests(project_root / "logs" / PACING_STATE_NAME)
    result = arxiv_search(
        query,
        max_results=max_results,
        categories=categories,
        date_from=date_from,
        date_to=date_to,
        timeout=timeout,
    )
    result["log_path"] = log_path.relative_to(project_root).as_posix()
    atomic_write_json(log_path, result)
    return result


def safe_relative_member(name: str) -> Path:
    if not name or "\\" in name:
        raise ValueError(f"unsafe archive member path: {name!r}")
    pure = PurePosixPath(name)
    if pure.is_absolute() or ".." in pure.parts:
        raise ValueError(f"unsafe archive member path: {name!r}")
    parts = [part for part in pure.parts if part not in {"", "."}]
    if not parts:
        raise ValueError(f"unsafe archive member path: {name!r}")
    return Path(*parts)


def copy_stream_limited(source: BinaryIO, destination: BinaryIO, *, limit: int) -> int:
    written = 0
    while True:
        chunk = source.read(min(1024 * 1024, limit - written + 1))
        if not chunk:
            break
        written += len(chunk)
        if written > limit:
            raise ValueError(f"extracted content exceeds maximum size of {limit} bytes")
        destination.write(chunk)
    return written


def extract_tar(archive: Path, destination: Path, *, max_files: int, max_bytes: int) -> list[Path]:
    with tarfile.open(archive, "r:*") as handle:
        members = handle.getmembers()
        for member in members:
            relative = safe_relative_member(member.name)
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"archive links/devices are not allowed: {member.name}")
        files = [
            member
            for member in members
            if member.isfile() and not is_macos_metadata_path(safe_relative_member(member.name))
        ]
        if len(files) > max_files:
            raise ValueError(f"archive contains more than {max_files} files")
        if sum(member.size for member in files) > max_bytes:
            raise ValueError(f"archive expands beyond {max_bytes} bytes")
        extracted: list[Path] = []
        for member in files:
            relative = safe_relative_member(member.name)
            output = destination / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            source = handle.extractfile(member)
            if source is None:
                raise ValueError(f"unable to read archive member: {member.name}")
            with source, output.open("wb") as destination_handle:
                copy_stream_limited(source, destination_handle, limit=member.size)
            extracted.append(output)
        return extracted


def extract_zip(archive: Path, destination: Path, *, max_files: int, max_bytes: int) -> list[Path]:
    with zipfile.ZipFile(archive) as handle:
        prepared: list[tuple[zipfile.ZipInfo, Path]] = []
        for item in handle.infolist():
            relative = safe_relative_member(item.filename)
            file_type = (item.external_attr >> 16) & 0o170000
            if file_type == stat.S_IFLNK:
                raise ValueError(f"archive links are not allowed: {item.filename}")
            if item.is_dir() or is_macos_metadata_path(relative):
                continue
            prepared.append((item, relative))
        if len(prepared) > max_files:
            raise ValueError(f"archive contains more than {max_files} files")
        if sum(item.file_size for item, _ in prepared) > max_bytes:
            raise ValueError(f"archive expands beyond {max_bytes} bytes")
        extracted: list[Path] = []
        for item, relative in prepared:
            output = destination / relative
            output.parent.mkdir(parents=True, exist_ok=True)
            with handle.open(item) as source, output.open("wb") as destination_handle:
                copy_stream_limited(source, destination_handle, limit=item.file_size)
            extracted.append(output)
        return extracted


def safe_extract_archive(
    archive: Path,
    destination: Path,
    *,
    max_files: int = DEFAULT_MAX_FILES,
    max_bytes: int = DEFAULT_MAX_BYTES,
) -> list[Path]:
    destination.mkdir(parents=True, exist_ok=True)
    if tarfile.is_tarfile(archive):
        return extract_tar(archive, destination, max_files=max_files, max_bytes=max_bytes)
    if zipfile.is_zipfile(archive):
        return extract_zip(archive, destination, max_files=max_files, max_bytes=max_bytes)
    with archive.open("rb") as source:
        prefix = source.read(64)
    if prefix.startswith(b"\x1f\x8b"):
        output = destination / "paper.tex"
        with gzip.open(archive, "rb") as source, output.open("wb") as target:
            copy_stream_limited(source, target, limit=max_bytes)
        return [output]
    if prefix.lstrip().startswith((b"\\documentclass", b"\\section", b"%")):
        if archive.stat().st_size > max_bytes:
            raise ValueError(f"TeX source exceeds {max_bytes} bytes")
        output = destination / "paper.tex"
        shutil.copyfile(archive, output)
        return [output]
    raise ValueError("source response is not a supported tar, zip, gzip, or TeX payload")


def choose_main_tex(files: list[Path]) -> Path | None:
    tex_files = [path for path in files if path.suffix.lower() == ".tex"]
    if not tex_files:
        return None
    documentclass = [
        path for path in tex_files if "\\documentclass" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    candidates = documentclass or tex_files
    return max(candidates, key=lambda path: path.stat().st_size)


def fetch_source(
    arxiv_id: str,
    output_dir: Path,
    *,
    timeout: int,
    max_files: int,
    max_bytes: int,
    retries: int = DEFAULT_SOURCE_RETRIES,
    pace: Callable[[], None] | None = None,
) -> dict[str, Any]:
    arxiv_id = validate_arxiv_id(arxiv_id)
    if not VERSIONED_ARXIV_ID_RE.search(arxiv_id):
        raise ValueError("arxiv-id must include an explicit version such as v1")
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"output directory is not empty: {output_dir}")
    attempts: list[dict[str, str]] = []
    payload: bytes | None = None
    final_url = ""
    content_type = ""
    for index, url in enumerate(
        (f"https://arxiv.org/e-print/{arxiv_id}", f"https://arxiv.org/src/{arxiv_id}")
    ):
        if pace is None and index:
            time.sleep(DEFAULT_REQUEST_INTERVAL_SECONDS)
        payload, final_url, content_type, url_attempts = request_source_bytes(
            url,
            timeout=timeout,
            max_bytes=max_bytes,
            retries=retries,
            pace=pace,
        )
        attempts.extend(url_attempts)
        if payload is not None:
            break
    if payload is None:
        raise RuntimeError("all arXiv source download attempts failed")

    output_dir.mkdir(parents=True, exist_ok=True)
    source_root = output_dir / "source"
    archive = output_dir / "source-package.bin"
    archive.write_bytes(payload)
    files = safe_extract_archive(
        archive, source_root, max_files=max_files, max_bytes=max_bytes
    )
    source_kind = "arxiv"
    package_sha256 = sha256_bytes(payload)
    package_bytes = len(payload)

    main_tex = choose_main_tex(files)
    file_records = [
        {
            "path": path.relative_to(output_dir).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        for path in sorted(files)
        if not is_macos_metadata_path(path.relative_to(output_dir))
    ]
    result = {
        "schema_version": 1,
        "arxiv_id": arxiv_id,
        "requested_version": (
            int(arxiv_id.rsplit("v", 1)[1])
            if re.search(r"v\d+$", arxiv_id)
            else None
        ),
        "version_resolution": "explicit",
        "fetched_at": utc_now(),
        "source_kind": source_kind,
        "final_url": final_url,
        "content_type": content_type,
        "package_sha256": package_sha256,
        "package_bytes": package_bytes,
        "main_tex": main_tex.relative_to(output_dir).as_posix() if main_tex else None,
        "attempts": attempts,
        "files": file_records,
    }
    atomic_write_json(output_dir / "source_manifest.json", result)
    return result


def fetch_source_to_project(
    project_root: Path,
    arxiv_id: str,
    *,
    timeout: int,
    max_files: int,
    max_bytes: int,
    retries: int = DEFAULT_SOURCE_RETRIES,
) -> dict[str, Any]:
    project_root = project_root.expanduser().resolve()
    if not (project_root / "project.json").is_file():
        raise ValueError("project-root must contain project.json")
    validated_id = validate_arxiv_id(arxiv_id)
    if not VERSIONED_ARXIV_ID_RE.search(validated_id):
        raise ValueError("arxiv-id must include an explicit version such as v1")
    output_dir = project_root / "literature" / validated_id

    def pace() -> None:
        pace_arxiv_requests(project_root / "logs" / PACING_STATE_NAME)

    result = fetch_source(
        validated_id,
        output_dir,
        timeout=timeout,
        max_files=max_files,
        max_bytes=max_bytes,
        retries=retries,
        pace=pace,
    )
    result["literature_path"] = output_dir.relative_to(project_root).as_posix()
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    search = subparsers.add_parser("search")
    search.add_argument("--project-root", type=Path, required=True)
    search.add_argument("--query", required=True)
    search.add_argument("--max-results", type=int, default=5)
    search.add_argument(
        "--category",
        action="append",
        required=True,
        help="arXiv category; repeat the flag to search multiple categories with OR.",
    )
    search.add_argument("--date-from", required=True)
    search.add_argument("--date-to", required=True)
    search.add_argument("--timeout", type=int, default=45)
    source = subparsers.add_parser("source")
    source.add_argument("--project-root", type=Path, required=True)
    source.add_argument(
        "--arxiv-id",
        required=True,
        help="A versioned arXiv ID ending in an explicit vN suffix.",
    )
    source.add_argument("--timeout", type=int, default=60)
    source.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    source.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "search":
            result = search_project(
                args.project_root,
                args.query,
                max_results=args.max_results,
                categories=args.category,
                date_from=args.date_from,
                date_to=args.date_to,
                timeout=args.timeout,
            )
        else:
            result = fetch_source_to_project(
                args.project_root,
                args.arxiv_id,
                timeout=args.timeout,
                max_files=args.max_files,
                max_bytes=args.max_bytes,
            )
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("status", "success") != "failed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
