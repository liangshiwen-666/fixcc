"""Tests for :mod:`fixcc.lsp` — the code-action server."""

from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import unittest

from helpers import bootstrap

bootstrap()

from fixcc.lsp import LanguageServer, _path_to_uri, _uri_to_path, _utf16_col  # noqa: E402

HAVE_GCC = shutil.which("gcc") is not None
ASCII_TEMP = tempfile.gettempdir().isascii()


def frame(payload) -> bytes:
    body = json.dumps(payload).encode("utf-8")
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def parse_messages(raw: bytes):
    messages = []
    while raw:
        head, _, rest = raw.partition(b"\r\n\r\n")
        length = int(head.decode("ascii").split(":", 1)[1].strip())
        messages.append(json.loads(rest[:length].decode("utf-8")))
        raw = rest[length:]
    return messages


def session(requests):
    stdin = io.BytesIO(b"".join(frame(r) for r in requests))
    stdout = io.BytesIO()
    LanguageServer(stdin, stdout).serve()
    return parse_messages(stdout.getvalue())


class ProtocolTest(unittest.TestCase):
    def test_initialize_reports_capabilities(self):
        replies = session([{"jsonrpc": "2.0", "id": 1, "method": "initialize"}])
        capabilities = replies[0]["result"]["capabilities"]
        self.assertIn("codeActionProvider", capabilities)
        self.assertEqual(capabilities["positionEncoding"], "utf-16")
        self.assertEqual(replies[0]["result"]["serverInfo"]["name"], "fixcc")

    def test_unknown_method_is_an_error(self):
        replies = session([{"jsonrpc": "2.0", "id": 2, "method": "nope"}])
        self.assertEqual(replies[0]["error"]["code"], -32601)

    def test_shutdown_stops_the_loop(self):
        replies = session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "shutdown"},
        ])
        self.assertEqual(len(replies), 2)
        self.assertIsNone(replies[1]["result"])


class Utf16Test(unittest.TestCase):
    def test_ascii_matches_bytes(self):
        self.assertEqual(_utf16_col("int x;", 5), 4)

    def test_bmp_characters_count_as_one_unit(self):
        # 'é' is two UTF-8 bytes but one UTF-16 code unit.
        text = "/* \u00e9 */ x"
        self.assertEqual(len(text.encode("utf-8")), 10)
        self.assertEqual(len(text), 9)
        self.assertEqual(_utf16_col(text, 10), 8)

    def test_astral_characters_count_as_two_units(self):
        # U+1F600 is one character but two UTF-16 code units.
        text = "\U0001F600x"
        self.assertEqual(len(text.encode("utf-8")), 5)
        self.assertEqual(_utf16_col(text, 5), 2)


class UriTest(unittest.TestCase):
    def test_file_uri_roundtrip(self):
        """file:///C:/dir/a.c must come back as a usable path on every OS."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "a b.c")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("int main(void) { return 0; }\n")
            # samefile: /tmp /var are symlinks on some systems (macOS resolves
            # /var -> /private/var in Path.resolve()).
            self.assertTrue(os.path.samefile(path, _uri_to_path(_path_to_uri(path))))


@unittest.skipUnless(HAVE_GCC and ASCII_TEMP, "needs gcc and an ASCII temp path")
class CodeActionTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "a.c")
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("int finish2(int n){return n;}\n"
                         "int main(void){int r = finish(3);return r;}\n")

    def tearDown(self):
        self.folder.cleanup()

    def test_diagnostics_are_reported(self):
        uri = _path_to_uri(self.path)
        replies = session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "textDocument/diagnostic",
             "params": {"textDocument": {"uri": uri}}},
        ])
        items = replies[1]["result"]["items"]
        self.assertTrue(any("finish" in item["message"] for item in items))
        self.assertTrue(all(item["source"] == "fixcc" for item in items))

    @unittest.skipUnless(HAVE_GCC, "gcc not available")
    def test_code_action_produces_a_text_edit(self):
        uri = _path_to_uri(self.path)
        replies = session([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "textDocument/diagnostic",
             "params": {"textDocument": {"uri": uri}}},
            {"jsonrpc": "2.0", "id": 3, "method": "textDocument/codeAction",
             "params": {"textDocument": {"uri": uri},
                        "range": {"start": {"line": 0, "character": 0},
                                  "end": {"line": 0, "character": 0}},
                        "context": {"diagnostics": []}}},
        ])
        actions = replies[2]["result"]
        self.assertTrue(actions)
        edit = actions[0]["edit"]["changes"][uri][0]
        self.assertEqual(edit["newText"], "finish2")
        self.assertEqual(edit["range"]["start"]["line"], 1)


if __name__ == "__main__":
    unittest.main()
