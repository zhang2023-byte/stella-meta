from __future__ import annotations

import gzip
import io
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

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
    <category term='astro-ph.GA'/>
    <arxiv:primary_category term='astro-ph.GA'/>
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
        self.assertEqual(parsed["results"][0]["primary_category"], "astro-ph.GA")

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

    def test_offline_source_records_version_without_network(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fallback = root / "paper.tex"
            fallback.write_text("\\documentclass{article}\n", encoding="utf-8")
            result = fetch_script.fetch_source(
                "2401.00001v2",
                root / "cache",
                fallback=fallback,
                timeout=1,
                max_files=10,
                max_bytes=1024,
                offline=True,
            )
            self.assertEqual(result["source_kind"], "fallback")
            self.assertEqual(result["requested_version"], 2)
            self.assertEqual(result["attempts"], [])
            self.assertTrue((root / "cache/source_manifest.json").is_file())


if __name__ == "__main__":
    unittest.main()
