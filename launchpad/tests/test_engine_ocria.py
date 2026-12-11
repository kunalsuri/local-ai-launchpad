"""Tests for launchpad/engines/ocria/server.py: OCRia-nano through LiteParse, a local OCR engine (D-10).

LiteParse is not installed in the project's Python, and must not be: a fake parser stands in. What is checked is the
engine's own behaviour: which files it accepts, that the file reaches the parser and is deleted afterwards, the
reply shape, where the model goes, and that a failure is said in words. The real LiteParse API these fakes copy was
read from its source (packages/python/liteparse/parser.py and models.py, LiteParse 2.23.3): parse(path) returns a
ParseResult with .text and .pages (each with .page_num and .markdown); models.pull(spec) returns the install folder
and reads LITEPARSE_MODEL_DIR.
"""
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_engine_server import Running, load_entry  # noqa: E402

ocria = load_entry("ocria", "engine_ocria")

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
PDF = b"%PDF-1.7\n" + b"x" * 32


class FakeParser:
    def __init__(self, fail=None):
        self.seen = []
        self.fail = fail

    def parse(self, path):
        p = Path(path)
        self.seen.append((p, p.suffix, p.read_bytes()))
        if self.fail:
            raise self.fail
        page = types.SimpleNamespace(page_num=1, markdown="# Invoice\n\nTotal: 42", text="Invoice Total: 42")
        return types.SimpleNamespace(text="# Invoice\n\nTotal: 42", pages=[page])


class TestReader(unittest.TestCase):
    def test_a_png_reaches_the_parser_as_a_file_and_is_deleted_after(self):
        parser = FakeParser()
        status, data = ocria.Reader(lambda: parser).read(PNG)
        self.assertEqual(status, 200)
        path, suffix, content = parser.seen[0]
        self.assertEqual((suffix, content), (".png", PNG))
        self.assertFalse(path.exists(), "the temporary copy is removed")
        self.assertEqual(data, {"text": "# Invoice\n\nTotal: 42",
                                "pages": [{"page": 1, "markdown": "# Invoice\n\nTotal: 42", "text": "Invoice Total: 42"}]})

    def test_each_page_keeps_its_plain_text_because_the_markdown_can_drop_lines(self):
        """Seen on 2026-12-11 with LiteParse 2.23.3 and OCRia-nano 1.5.0 on a rendered invoice: the title was read
        (confidence 0.99, in page.text) but missing from page.markdown and result.text, at 150, 250 and 300 DPI."""
        page = types.SimpleNamespace(page_num=1, markdown="Customer: Northwind", text="INVOICE 2026-117\n\nCustomer: Northwind")
        reply = ocria.to_reply(types.SimpleNamespace(text="Customer: Northwind", pages=[page]))
        self.assertIn("INVOICE 2026-117", reply["pages"][0]["text"])

    def test_the_type_is_read_from_the_file_itself(self):
        for data, suffix in ((PDF, ".pdf"), (PNG, ".png"), (b"\xff\xd8\xff\xe0" + b"0" * 8, ".jpg"),
                             (b"II*\x00" + b"0" * 8, ".tiff"), (b"MM\x00*" + b"0" * 8, ".tiff")):
            with self.subTest(suffix=suffix):
                parser = FakeParser()
                self.assertEqual(ocria.Reader(lambda: parser).read(data)[0], 200)
                self.assertEqual(parser.seen[0][1], suffix)

    def test_anything_else_is_refused_before_the_parser_sees_it(self):
        parser = FakeParser()
        reader = ocria.Reader(lambda: parser)
        status, data = reader.read(b"just some text")
        self.assertEqual(status, 415)
        self.assertIn("PDF", data["error"])
        status, data = reader.read(b"")
        self.assertEqual(status, 400)
        self.assertEqual(parser.seen, [])

    def test_the_parser_is_made_once_and_only_when_first_needed(self):
        made = []
        reader = ocria.Reader(lambda: made.append(1) or FakeParser())
        self.assertEqual(made, [])
        reader.read(PNG)
        reader.read(PDF)
        self.assertEqual(made, [1])

    def test_the_temporary_copy_is_removed_when_the_parser_fails(self):
        parser = FakeParser(fail=RuntimeError("model missing"))
        with self.assertRaises(RuntimeError):
            ocria.Reader(lambda: parser).read(PNG)
        self.assertFalse(parser.seen[0][0].exists())

    def test_a_page_without_markdown_falls_back_to_its_text(self):
        result = types.SimpleNamespace(text="t", pages=[types.SimpleNamespace(page_num=3, markdown=None, text="plain")])
        self.assertEqual(ocria.to_reply(result)["pages"], [{"page": 3, "markdown": "plain", "text": "plain"}])


class TestModelFolder(unittest.TestCase):
    def test_the_model_goes_into_the_projects_models_folder_unless_the_user_chose_one(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ocria.use_model_dir(), ocria.MODEL_DIR)
            self.assertEqual(os.environ["LITEPARSE_MODEL_DIR"], str(ocria.MODEL_DIR))
        with mock.patch.dict(os.environ, {"LITEPARSE_MODEL_DIR": "/elsewhere"}, clear=True):
            self.assertEqual(ocria.use_model_dir(), Path("/elsewhere"))
        self.assertEqual(ocria.MODEL_DIR.parts[-2:], ("models", "engines"))

    def test_pull_asks_liteparse_for_ocria_nano_with_the_folder_set_and_states_the_licence(self):
        calls = []
        fake = types.SimpleNamespace(pull=lambda spec: calls.append((spec, os.environ.get("LITEPARSE_MODEL_DIR")))
                                     or "/m/ocria-nano")
        out = []
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(ocria.pull(fake, say=out.append), "/m/ocria-nano")
        self.assertEqual(calls, [("ocria-nano", str(ocria.MODEL_DIR))])
        self.assertTrue(any("licence" in line.lower() for line in out), out)


class TestServer(unittest.TestCase):
    def test_health_says_whether_the_model_is_there_and_ocr_answers_over_http(self):
        parser = FakeParser()
        run = Running(self, ocria.make_server(0, ocria.Reader(lambda: parser)))
        status, data, _ = run.call("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual((data["engine"], data["model"]), ("ocria", "ocria-nano"))
        self.assertIn("model_installed", data)
        status, data, _ = run.call("POST", "/v1/ocr", body=PNG, headers={"Content-Type": "image/png"})
        self.assertEqual(status, 200)
        self.assertEqual(data["pages"][0]["markdown"], "# Invoice\n\nTotal: 42")

    def test_a_parser_failure_is_said_in_words(self):
        run = Running(self, ocria.make_server(0, ocria.Reader(lambda: FakeParser(fail=RuntimeError("no model")))))
        status, data, _ = run.call("POST", "/v1/ocr", body=PNG)
        self.assertEqual(status, 500)
        self.assertIn("no model", data["error"])

    def test_the_ocr_page_is_served_at_the_root_and_reads_a_file_from_the_same_origin(self):
        """The page and the engine share one origin, so the page's POST passes the Origin check unchanged."""
        from test_engine_server import get_raw
        parser = FakeParser()
        run = Running(self, ocria.make_server(0, ocria.Reader(lambda: parser)))
        status, reply, body = get_raw(run.port, "/")
        self.assertEqual(status, 200)
        self.assertEqual(body.replace(b' nonce="', b'"').split(b'"')[0], ocria.PAGE.read_bytes().split(b'"')[0])
        self.assertIn(b"<title>OCR", body)
        self.assertIn("connect-src 'self'", reply.getheader("Content-Security-Policy"))
        own = f"http://127.0.0.1:{run.port}"
        status, data, _ = run.call("POST", "/v1/ocr", body=PNG, headers={"Origin": own})
        self.assertEqual(status, 200)
        self.assertEqual(data["pages"][0]["text"], "Invoice Total: 42")

    def test_the_page_is_the_shared_ui_one(self):
        self.assertEqual(ocria.PAGE, ocria.HERE.parents[1] / "ui" / "ocr" / "index.html")
        self.assertTrue(ocria.PAGE.is_file())

    def test_the_manifest_and_the_server_agree(self):
        import json
        manifest = json.loads((ocria.HERE / "engine.json").read_text(encoding="utf-8"))
        self.assertIn("POST /v1/ocr", manifest["api"]["routes"])
        self.assertEqual(manifest["api"]["page"], "/")
        self.assertEqual(manifest["setup"], ["--pull"])
        for host in ("huggingface.co", "api.nuget.org", "github.com"):
            self.assertIn(host, manifest["hosts"])
        self.assertEqual((ocria.HERE / "requirements.txt").read_text(encoding="utf-8").split("#")[0].strip(),
                         "liteparse==2.23.3")


if __name__ == "__main__":
    unittest.main()
