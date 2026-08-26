from __future__ import annotations

import gzip
import io
import json
import tarfile
import tempfile
import unittest
import urllib.error
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

from _support import load_script


fetch_script = load_script("fetch.py", "stella_meta_fetch")


ATOM_SAMPLE = b"""<?xml version='1.0' encoding='UTF-8'?>
<feed xmlns='http://www.w3.org/2005/Atom'
      xmlns:opensearch='http://a9.com/-/spec/opensearch/1.1/'
      xmlns:arxiv='http://arxiv.org/schemas/atom'>
  <opensearch:totalResults>1</opensearch:totalResults>
  <entry>
    <id>https://arxiv.org/abs/2401.00001v2</id>
    <title>  A test paper  </title>
    <summary> Test abstract. </summary>
    <published>2024-01-01T00:00:00Z</published>
    <updated>2024-01-02T00:00:00Z</updated>
    <author><name>A. Expert</name></author>
    <category term='cs.AI'/>
    <arxiv:primary_category term='cs.AI'/>
    <link rel='alternate' href='https://arxiv.org/abs/2401.00001v2'/>
    <link title='pdf' href='https://arxiv.org/pdf/2401.00001v2'/>
  </entry>
</feed>
"""


class FetchTest(unittest.TestCase):
    def make_tar(self, path: Path, name: str, payload: bytes, *, kind: bytes | None = None) -> None:
        with tarfile.open(path, "w:gz") as handle:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            if kind is not None:
                info.type = kind
                info.size = 0
                info.linkname = "target"
            handle.addfile(info, io.BytesIO(payload) if info.size else None)

    def test_parse_atom(self) -> None:
        parsed = fetch_script.parse_atom(ATOM_SAMPLE)
        self.assertEqual(parsed["total"], 1)
        self.assertEqual(parsed["results"][0]["arxiv_id"], "2401.00001v2")
        self.assertEqual(parsed["results"][0]["primary_category"], "cs.AI")

    def test_parse_atom_rejects_doctype_and_entity_declarations(self) -> None:
        evil = (
            b"<?xml version='1.0'?>\n"
            b"<!DOCTYPE feed [<!ENTITY xxe 'expanded-bomb'>]>\n"
            b"<feed>&xxe;</feed>"
        )
        with self.assertRaisesRegex(ValueError, "(?i)doctype|forbidden"):
            fetch_script.parse_atom(evil)

    def test_request_urls_must_be_public_arxiv_hosts(self) -> None:
        for url in (
            "https://arxiv.org/e-print/2401.00001v2",
            "https://export.arxiv.org/api/query?search_query=all:x",
        ):
            self.assertEqual(fetch_script.validate_request_url(url), url)
        for url in (
            "http://localhost/e-print/2401.00001v2",
            "http://127.0.0.1/e-print/2401.00001v2",
            "http://[::1]/api/query",
            "http://10.0.0.5/e-print/2401.00001v2",
            "http://192.168.1.4/e-print/2401.00001v2",
            "http://169.254.169.254/latest/meta-data",
            "file:///etc/passwd",
            "https://evil.example.example/e-print/2401.00001v2",
        ):
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "request URL"):
                fetch_script.validate_request_url(url)

    def test_search_retries_rate_limit(self) -> None:
        error = urllib.error.HTTPError("https://example.invalid", 429, "limited", {}, None)
        response = (ATOM_SAMPLE, "https://example.invalid", "application/atom+xml")
        with mock.patch.object(fetch_script, "request_bytes", side_effect=[error, response]), mock.patch.object(
            fetch_script.time, "sleep"
        ) as sleep:
            payload, final_url, content_type, attempts = fetch_script.request_search_bytes(
                "https://example.invalid", timeout=1
            )
        self.assertEqual((payload, final_url, content_type), response)
        self.assertEqual([item["status"] for item in attempts], ["failed", "downloaded"])
        sleep.assert_called_once_with(3)

    def test_search_retries_read_timeout(self) -> None:
        response = (ATOM_SAMPLE, "https://example.invalid", "application/atom+xml")
        with mock.patch.object(
            fetch_script,
            "request_bytes",
            side_effect=[TimeoutError("slow"), response],
        ), mock.patch.object(fetch_script.time, "sleep") as sleep:
            payload, final_url, content_type, attempts = fetch_script.request_search_bytes(
                "https://example.invalid", timeout=1
            )
        self.assertEqual((payload, final_url, content_type), response)
        self.assertEqual([item["status"] for item in attempts], ["failed", "downloaded"])
        sleep.assert_called_once_with(3)

    def test_search_is_bounded_by_dates_and_or_categories(self) -> None:
        response = (
            ATOM_SAMPLE,
            "https://example.invalid",
            "application/atom+xml",
            [{"attempt": 1, "status": "downloaded"}],
        )
        with mock.patch.object(fetch_script, "request_search_bytes", return_value=response) as request:
            result = fetch_script.arxiv_search(
                "measurement extraction",
                max_results=5,
                categories=["cs.AI", "stat.ML"],
                date_from="2024-01-01",
                date_to="2024-01-31",
                timeout=10,
            )
        url = request.call_args.args[0]
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["search_query"][0]
        self.assertEqual(
            query,
            'all:"measurement extraction" AND submittedDate:[202401010000 TO 202401312359] '
            "AND (cat:cs.AI OR cat:stat.ML)",
        )
        self.assertEqual(result["categories"], ["cs.AI", "stat.ML"])
        self.assertEqual(result["status"], "success")

    def test_search_writes_one_non_overwriting_log(self) -> None:
        response = (
            ATOM_SAMPLE,
            "https://example.invalid",
            "application/atom+xml",
            [{"attempt": 1, "status": "downloaded"}],
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "project.json").write_text("{}\n", encoding="utf-8")
            with mock.patch.object(fetch_script, "request_search_bytes", return_value=response), mock.patch.object(
                fetch_script, "utc_path_stamp", return_value="20260812T010203000000Z"
            ):
                result = fetch_script.search_project(
                    root,
                    "measurement extraction",
                    max_results=5,
                    categories=["cs.AI"],
                    date_from="2024-01-01",
                    date_to="2024-01-31",
                    timeout=1,
                )
                with self.assertRaisesRegex(ValueError, "refusing to overwrite search log"):
                    fetch_script.search_project(
                        root,
                        "measurement extraction",
                        max_results=5,
                        categories=["cs.AI"],
                        date_from="2024-01-01",
                        date_to="2024-01-31",
                        timeout=1,
                    )
            log = root / result["log_path"]
            self.assertTrue(log.is_file())
            self.assertEqual(json.loads(log.read_text(encoding="utf-8"))["status"], "success")

    def test_final_search_failure_is_logged(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "project.json").write_text("{}\n", encoding="utf-8")
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                side_effect=[TimeoutError("slow-1"), TimeoutError("slow-2"), TimeoutError("slow-3")],
            ), mock.patch.object(fetch_script.time, "sleep"), mock.patch.object(
                fetch_script, "utc_path_stamp", return_value="20260812T010204000000Z"
            ):
                result = fetch_script.search_project(
                    root,
                    "measurement extraction",
                    max_results=5,
                    categories=["cs.AI"],
                    date_from="2024-01-01",
                    date_to="2024-01-31",
                    timeout=1,
                )
            self.assertEqual(result["status"], "failed")
            self.assertEqual(len(result["attempts"]), 3)
            self.assertTrue((root / result["log_path"]).is_file())

    def test_safe_tar_extracts_tex(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "source.tar.gz"
            self.make_tar(archive, "paper/main.tex", b"\\documentclass{article}\n")
            files = fetch_script.safe_extract_archive(archive, root / "out")
            self.assertEqual(files[0].relative_to(root / "out").as_posix(), "paper/main.tex")

    def test_tar_path_traversal_and_links_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            traversal = root / "traversal.tar.gz"
            self.make_tar(traversal, "../escape.tex", b"bad")
            with self.assertRaisesRegex(ValueError, "unsafe archive"):
                fetch_script.safe_extract_archive(traversal, root / "out1")
            symlink = root / "symlink.tar.gz"
            self.make_tar(symlink, "paper.tex", b"", kind=tarfile.SYMTYPE)
            with self.assertRaisesRegex(ValueError, "links/devices"):
                fetch_script.safe_extract_archive(symlink, root / "out2")

    def test_archive_limits_and_single_gzip(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "large.tar.gz"
            self.make_tar(archive, "paper.tex", b"12345")
            with self.assertRaisesRegex(ValueError, "expands beyond"):
                fetch_script.safe_extract_archive(archive, root / "out1", max_bytes=4)
            single = root / "paper.gz"
            single.write_bytes(gzip.compress(b"\\documentclass{article}\n"))
            files = fetch_script.safe_extract_archive(single, root / "out2")
            self.assertEqual(files[0].name, "paper.tex")
            with self.assertRaisesRegex(ValueError, "exceeds maximum size"):
                fetch_script.safe_extract_archive(single, root / "out3", max_bytes=4)
            raw = root / "raw.tex"
            raw.write_bytes(b"\\documentclass{article}\n")
            with self.assertRaisesRegex(ValueError, "TeX source exceeds"):
                fetch_script.safe_extract_archive(raw, root / "out4", max_bytes=4)

    def test_zip_preflight_leaves_no_partial_files(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("safe.tex", "safe")
                handle.writestr("../escape.tex", "bad")
            output = root / "out"
            with self.assertRaisesRegex(ValueError, "unsafe archive"):
                fetch_script.safe_extract_archive(archive, output)
            self.assertFalse((output / "safe.tex").exists())

    def test_macos_metadata_is_not_extracted(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "metadata.zip"
            with zipfile.ZipFile(archive, "w") as handle:
                handle.writestr("main.tex", "\\documentclass{article}\n")
                handle.writestr(".DS_Store", "junk")
                handle.writestr("__MACOSX/._main.tex", "junk")
                handle.writestr("figures/._plot.pdf", "junk")
            files = fetch_script.safe_extract_archive(archive, root / "out")
            self.assertEqual([path.name for path in files], ["main.tex"])
            self.assertFalse((root / "out/.DS_Store").exists())

    def test_source_download_records_version_and_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "source.tar.gz"
            self.make_tar(archive, "main.tex", b"\\documentclass{article}\n")
            url = "https://arxiv.org/e-print/2401.00001v2"
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                return_value=(archive.read_bytes(), url, "application/gzip"),
            ):
                (root / "project.json").write_text("{}\n", encoding="utf-8")
                result = fetch_script.fetch_source_to_project(
                    root,
                    "2401.00001v2",
                    timeout=1,
                    max_files=10,
                    max_bytes=1024 * 1024,
                )
            self.assertEqual(result["source_kind"], "arxiv")
            self.assertEqual(result["requested_version"], 2)
            self.assertEqual(result["attempts"], [{"url": url, "status": "downloaded"}])
            self.assertEqual(result["main_tex"], "source/main.tex")
            self.assertEqual(result["literature_path"], "literature/2401.00001v2")
            self.assertTrue((root / "literature/2401.00001v2/source_manifest.json").is_file())
            with self.assertRaisesRegex(ValueError, "explicit version"):
                fetch_script.fetch_source_to_project(
                    root,
                    "2401.00001",
                    timeout=1,
                    max_files=10,
                    max_bytes=1024 * 1024,
                )

    def test_source_retries_rate_limit_then_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "source.tar.gz"
            self.make_tar(archive, "main.tex", b"\\documentclass{article}\n")
            url = "https://arxiv.org/e-print/2401.00001v2"
            error = urllib.error.HTTPError(url, 429, "limited", {}, None)
            response = (archive.read_bytes(), url, "application/gzip")
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                side_effect=[error, response],
            ), mock.patch.object(fetch_script.time, "sleep") as sleep:
                result = fetch_script.fetch_source(
                    "2401.00001v2",
                    Path(temporary) / "literature" / "2401.00001v2",
                    timeout=1,
                    max_files=10,
                    max_bytes=1024 * 1024,
                )
            self.assertEqual(
                result["attempts"],
                [
                    {"url": url, "status": "failed", "error": "HTTP 429: limited"},
                    {"url": url, "status": "downloaded"},
                ],
            )
            sleep.assert_called_once_with(3)

    def test_source_falls_back_to_src_url_after_retries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "source.tar.gz"
            self.make_tar(archive, "main.tex", b"\\documentclass{article}\n")
            e_print = "https://arxiv.org/e-print/2401.00001v2"
            src = "https://arxiv.org/src/2401.00001v2"
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                side_effect=[
                    TimeoutError("slow-1"),
                    TimeoutError("slow-2"),
                    TimeoutError("slow-3"),
                    (archive.read_bytes(), src, "application/gzip"),
                ],
            ), mock.patch.object(fetch_script.time, "sleep") as sleep:
                result = fetch_script.fetch_source(
                    "2401.00001v2",
                    Path(temporary) / "literature" / "2401.00001v2",
                    timeout=1,
                    max_files=10,
                    max_bytes=1024 * 1024,
                )
            self.assertEqual(
                [(item["url"], item["status"]) for item in result["attempts"]],
                [(e_print, "failed")] * 3 + [(src, "downloaded")],
            )
            self.assertEqual(
                [call.args[0] for call in sleep.call_args_list],
                [3, 6, 3.0],
            )

    def test_source_gives_up_after_all_retries(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "literature" / "2401.00001v2"
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                side_effect=TimeoutError("slow"),
            ), mock.patch.object(fetch_script.time, "sleep"):
                with self.assertRaisesRegex(RuntimeError, "all arXiv source download attempts failed"):
                    fetch_script.fetch_source(
                        "2401.00001v2",
                        output,
                        timeout=1,
                        max_files=10,
                        max_bytes=1024 * 1024,
                    )
            self.assertFalse(output.exists())

    def test_source_oversize_package_is_not_retried(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                side_effect=ValueError("download exceeds maximum size of 4 bytes"),
            ) as request, mock.patch.object(fetch_script.time, "sleep") as sleep:
                with self.assertRaisesRegex(ValueError, "exceeds maximum size"):
                    fetch_script.fetch_source(
                        "2401.00001v2",
                        Path(temporary) / "literature" / "2401.00001v2",
                        timeout=1,
                        max_files=10,
                        max_bytes=4,
                    )
            request.assert_called_once()
            sleep.assert_not_called()

    def test_consecutive_downloads_wait_for_the_pacing_slot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "project.json").write_text("{}\n", encoding="utf-8")
            archive = root / "source.tar.gz"
            self.make_tar(archive, "main.tex", b"\\documentclass{article}\n")
            url = "https://arxiv.org/e-print/2401.00001v2"
            sleeps: list[float] = []
            with mock.patch.object(
                fetch_script,
                "request_bytes",
                return_value=(archive.read_bytes(), url, "application/gzip"),
            ), mock.patch.object(
                fetch_script.time, "time", return_value=1000.0
            ), mock.patch.object(
                fetch_script.time, "sleep", side_effect=sleeps.append
            ):
                fetch_script.fetch_source_to_project(
                    root, "2401.00001v2", timeout=1, max_files=10, max_bytes=1024 * 1024
                )
                self.assertEqual(sleeps, [])
                fetch_script.fetch_source_to_project(
                    root, "2401.00002v2", timeout=1, max_files=10, max_bytes=1024 * 1024
                )
            self.assertEqual(sleeps, [3.0])
            state = json.loads(
                (root / "logs" / ".arxiv-pacing.json").read_text(encoding="utf-8")
            )
            self.assertEqual(state["last_request_started_at"], 1000.0)


if __name__ == "__main__":
    unittest.main()
