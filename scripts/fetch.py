#!/usr/bin/env python3
"""Search arXiv metadata or safely fetch one arXiv source package."""

from __future__ import annotations

import argparse
import gzip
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
from typing import Any, BinaryIO

from _common import (
    atomic_write_json,
    sha256_bytes,
    sha256_file,
    utc_now,
    validate_arxiv_id,
)


API_URL = "https://export.arxiv.org/api/query"
USER_AGENT = "stella-meta/0.1 (+https://github.com/)"
ATOM = "http://www.w3.org/2005/Atom"
ARXIV = "http://arxiv.org/schemas/atom"
OPENSEARCH = "http://a9.com/-/spec/opensearch/1.1/"
DEFAULT_MAX_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_FILES = 2_000
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def tag(namespace: str, name: str) -> str:
    return f"{{{namespace}}}{name}"


def compact(text: str | None) -> str:
    return " ".join((text or "").split())


def parse_atom(payload: bytes) -> dict[str, Any]:
    root = ET.fromstring(payload)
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
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        final_url = response.geturl()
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


def arxiv_search(
    query: str,
    *,
    max_results: int,
    category: str | None,
    date_from: str | None,
    date_to: str | None,
    timeout: int,
) -> dict[str, Any]:
    phrase = query.replace('"', "").strip()
    if not phrase:
        raise ValueError("query must be non-empty")
    if not 1 <= max_results <= 100:
        raise ValueError("max-results must be between 1 and 100")
    terms = [f'all:"{phrase}"']
    if category:
        terms.append(f"cat:{category.strip()}")
    if bool(date_from) != bool(date_to):
        raise ValueError("date-from and date-to must be provided together")
    if date_from and date_to:
        if not DATE_RE.fullmatch(date_from) or not DATE_RE.fullmatch(date_to):
            raise ValueError("dates must use YYYY-MM-DD")
        if date_from > date_to:
            raise ValueError("date-from must not be later than date-to")
        start = date_from.replace("-", "") + "0000"
        end = date_to.replace("-", "") + "2359"
        terms.append(f"submittedDate:[{start} TO {end}]")
    params = {
        "search_query": " AND ".join(terms),
        "start": 0,
        "max_results": max_results,
        "sortBy": "submittedDate",
        "sortOrder": "descending",
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    payload, final_url, content_type = request_bytes(
        url, timeout=timeout, max_bytes=10 * 1024 * 1024
    )
    parsed = parse_atom(payload)
    return {
        "schema_version": 1,
        "fetched_at": utc_now(),
        "query": query,
        "request_url": final_url,
        "content_type": content_type,
        **parsed,
    }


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
        files = [member for member in members if member.isfile()]
        if len(files) > max_files:
            raise ValueError(f"archive contains more than {max_files} files")
        for member in members:
            safe_relative_member(member.name)
            if member.issym() or member.islnk() or member.isdev():
                raise ValueError(f"archive links/devices are not allowed: {member.name}")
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
        entries = [item for item in handle.infolist() if not item.is_dir()]
        if len(entries) > max_files:
            raise ValueError(f"archive contains more than {max_files} files")
        if sum(item.file_size for item in entries) > max_bytes:
            raise ValueError(f"archive expands beyond {max_bytes} bytes")
        prepared: list[tuple[zipfile.ZipInfo, Path]] = []
        for item in entries:
            relative = safe_relative_member(item.filename)
            file_type = (item.external_attr >> 16) & 0o170000
            if file_type == stat.S_IFLNK:
                raise ValueError(f"archive links are not allowed: {item.filename}")
            prepared.append((item, relative))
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


def copy_fallback(source: Path, destination: Path, *, max_files: int, max_bytes: int) -> list[Path]:
    source = source.expanduser().resolve()
    if source.is_file():
        return safe_extract_archive(source, destination, max_files=max_files, max_bytes=max_bytes)
    if not source.is_dir():
        raise ValueError(f"fallback does not exist: {source}")
    candidates = sorted(path for path in source.rglob("*") if path.is_file())
    if any(path.is_symlink() for path in source.rglob("*")):
        raise ValueError("fallback directory may not contain symbolic links")
    if len(candidates) > max_files or sum(path.stat().st_size for path in candidates) > max_bytes:
        raise ValueError("fallback directory exceeds extraction limits")
    outputs: list[Path] = []
    for path in candidates:
        output = destination / path.relative_to(source)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, output)
        outputs.append(output)
    return outputs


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
    fallback: Path | None,
    timeout: int,
    max_files: int,
    max_bytes: int,
    offline: bool = False,
) -> dict[str, Any]:
    arxiv_id = validate_arxiv_id(arxiv_id)
    output_dir = output_dir.expanduser().resolve()
    if output_dir.exists() and any(output_dir.iterdir()):
        raise ValueError(f"output directory is not empty: {output_dir}")
    attempts: list[dict[str, str]] = []
    payload: bytes | None = None
    final_url = ""
    content_type = ""
    if offline and fallback is None:
        raise ValueError("--offline requires --fallback")
    if not offline:
        for index, url in enumerate(
            (f"https://arxiv.org/e-print/{arxiv_id}", f"https://arxiv.org/src/{arxiv_id}")
        ):
            if index:
                time.sleep(3)
            try:
                payload, final_url, content_type = request_bytes(
                    url, timeout=timeout, max_bytes=max_bytes
                )
                attempts.append({"url": url, "status": "downloaded"})
                break
            except (OSError, ValueError, urllib.error.URLError) as exc:
                attempts.append({"url": url, "status": "failed", "error": str(exc)})

    output_dir.mkdir(parents=True, exist_ok=True)
    source_root = output_dir / "source"
    if payload is not None:
        archive = output_dir / "source-package.bin"
        archive.write_bytes(payload)
        files = safe_extract_archive(
            archive, source_root, max_files=max_files, max_bytes=max_bytes
        )
        source_kind = "arxiv"
        package_sha256 = sha256_bytes(payload)
        package_bytes = len(payload)
    elif fallback is not None:
        files = copy_fallback(
            fallback, source_root, max_files=max_files, max_bytes=max_bytes
        )
        source_kind = "fallback"
        package_sha256 = ""
        package_bytes = sum(path.stat().st_size for path in files)
    else:
        raise RuntimeError("all arXiv source attempts failed and no fallback was provided")

    main_tex = choose_main_tex(files)
    file_records = [
        {
            "path": path.relative_to(output_dir).as_posix(),
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        for path in sorted(files)
    ]
    result = {
        "schema_version": 1,
        "arxiv_id": arxiv_id,
        "requested_version": (
            int(arxiv_id.rsplit("v", 1)[1])
            if re.search(r"v\d+$", arxiv_id)
            else None
        ),
        "version_resolution": (
            "explicit" if re.search(r"v\d+$", arxiv_id) else "latest-at-fetch-time"
        ),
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    search = subparsers.add_parser("search")
    search.add_argument("--query", required=True)
    search.add_argument("--output", type=Path, required=True)
    search.add_argument("--max-results", type=int, default=5)
    search.add_argument("--category")
    search.add_argument("--date-from")
    search.add_argument("--date-to")
    search.add_argument("--timeout", type=int, default=45)
    source = subparsers.add_parser("source")
    source.add_argument("--arxiv-id", required=True)
    source.add_argument("--output-dir", type=Path, required=True)
    source.add_argument("--fallback", type=Path)
    source.add_argument("--timeout", type=int, default=60)
    source.add_argument("--max-files", type=int, default=DEFAULT_MAX_FILES)
    source.add_argument("--max-bytes", type=int, default=DEFAULT_MAX_BYTES)
    source.add_argument(
        "--offline",
        action="store_true",
        help="Skip network access and use --fallback immediately.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "search":
            output = args.output.expanduser().resolve()
            if output.exists():
                raise ValueError(f"refusing to overwrite: {output}")
            result = arxiv_search(
                args.query,
                max_results=args.max_results,
                category=args.category,
                date_from=args.date_from,
                date_to=args.date_to,
                timeout=args.timeout,
            )
            atomic_write_json(output, result)
        else:
            result = fetch_source(
                args.arxiv_id,
                args.output_dir,
                fallback=args.fallback,
                timeout=args.timeout,
                max_files=args.max_files,
                max_bytes=args.max_bytes,
                offline=args.offline,
            )
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
