"""A tiny Language Server that exposes fixcc's fixits as code actions.

This is the second consumer of the same ``Diagnostic`` / ``FixIt`` data that the
CLI uses: instead of prompting in a terminal, an editor asks for diagnostics and
quick fixes over LSP (stdio, ``Content-Length`` framing).

Supported methods
-----------------
``initialize``                     capabilities
``textDocument/diagnostic``        pull diagnostics for a file
``textDocument/codeAction``        quick fixes for a range
``shutdown`` / ``exit``            lifecycle

The server is deliberately small: it shells out to the compiler for the file,
runs the inference and advice layers, and converts byte spans to LSP ranges
(UTF-16 code units, as the spec requires).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import __version__
from .advice import advise
from .infer import enrich
from .model import Diagnostic, SourceFile, Span
from .parsers import parse_auto

#: LSP position encoding used by this server.
ENCODING = "utf-16"


class RpcError(Exception):
    """A JSON-RPC error that should be returned to the client."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _uri_to_path(uri: str) -> str:
    if uri.startswith("file://"):
        from urllib.parse import unquote, urlparse
        from urllib.request import url2pathname

        parsed = urlparse(uri)
        # url2pathname handles the Windows form file:///C:/dir/a.c -> C:\dir\a.c
        return url2pathname(unquote(parsed.path))
    return uri


def _path_to_uri(path: str) -> str:
    from pathlib import Path

    return Path(path).resolve().as_uri()


def _utf16_col(line_text: str, byte_column: int) -> int:
    """Convert a 1-based byte column into a 0-based UTF-16 column."""
    prefix = line_text.encode("utf-8")[: max(byte_column - 1, 0)]
    decoded = prefix.decode("utf-8", errors="ignore")
    return len(decoded.encode("utf-16-le")) // 2


def _range_for(source: SourceFile, span: Span) -> Dict[str, Any]:
    line_text = source.line_text(span.line)
    start_col = _utf16_col(line_text, span.byte_column)
    end_col = _utf16_col(line_text, span.byte_column + span.byte_length)
    return {
        "start": {"line": span.line - 1, "character": start_col},
        "end": {"line": span.line - 1, "character": end_col},
    }


def _compiler_command(path: str) -> List[str]:
    import shutil

    from .compiler import DIAGNOSTIC_FLAGS, diagnostic_dialect

    compiler = shutil.which("gcc") or shutil.which("clang") or "cc"
    dialect = diagnostic_dialect(compiler)
    flag = DIAGNOSTIC_FLAGS.get(dialect)
    command = [compiler]
    if flag:
        command.append(flag)
    command.extend(["-fsyntax-only", path])
    return command


def analyse(path: str) -> List[Diagnostic]:
    """Compile ``path`` and return the enriched diagnostics."""
    try:
        completed = subprocess.run(
            _compiler_command(path), stdout=subprocess.PIPE, stderr=subprocess.STDOUT
        )
    except OSError:
        return []
    output = completed.stdout.decode("utf-8", errors="replace")
    diagnostics, _ = parse_auto(output)
    if not diagnostics:
        return []
    diagnostics = enrich(diagnostics, [path], 3)
    source = SourceFile.load(path)
    return advise(diagnostics, {path: source})


class LanguageServer:
    """Minimal JSON-RPC server speaking LSP over a pair of binary streams."""

    def __init__(self, stdin, stdout):
        self.stdin = stdin
        self.stdout = stdout
        self._cache: Dict[str, List[Diagnostic]] = {}
        self._shutdown = False

    # -- framing -----------------------------------------------------------

    def _read_message(self) -> Optional[Dict[str, Any]]:
        length = 0
        while True:
            line = self.stdin.readline()
            if not line:
                return None
            text = line.decode("ascii", errors="ignore").strip()
            if not text:
                break
            if text.lower().startswith("content-length:"):
                length = int(text.split(":", 1)[1].strip())
        body = self.stdin.read(length)
        if not body:
            return None
        try:
            return json.loads(body.decode("utf-8"))
        except json.JSONDecodeError:
            raise RpcError(-32700, "Parse error")

    def _send(self, payload: Dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        header = f"Content-Length: {len(body)}\r\n\r\n".encode("ascii")
        self.stdout.write(header + body)
        self.stdout.flush()

    def _reply(self, request_id: Any, result: Any) -> None:
        self._send({"jsonrpc": "2.0", "id": request_id, "result": result})

    def _fail(self, request_id: Any, code: int, message: str) -> None:
        self._send(
            {"jsonrpc": "2.0", "id": request_id,
             "error": {"code": code, "message": message}}
        )

    # -- dispatch ----------------------------------------------------------

    def handle(self, message: Dict[str, Any]) -> None:
        method = message.get("method", "")
        request_id = message.get("id")

        if method == "initialize":
            self._reply(request_id, {
                "capabilities": {
                    "textDocumentSync": 1,
                    "diagnosticProvider": {
                        "interFileDependencies": False,
                        "workspaceDiagnostics": False,
                    },
                    "codeActionProvider": True,
                    "positionEncoding": ENCODING,
                },
                "serverInfo": {"name": "fixcc", "version": __version__},
            })
            return

        if method in ("shutdown",):
            self._shutdown = True
            self._reply(request_id, None)
            return

        if method == "exit":
            return

        if method == "textDocument/diagnostic":
            params = message.get("params") or {}
            path = _uri_to_path(params.get("textDocument", {}).get("uri", ""))
            diagnostics = analyse(path) if os.path.isfile(path) else []
            self._cache[path] = diagnostics
            try:
                source = SourceFile.load(path)
            except OSError:
                source = None
            items = [self._to_lsp(d, source) for d in diagnostics] if source else []
            self._reply(request_id, {"kind": "full", "items": items})
            return

        if method == "textDocument/codeAction":
            params = message.get("params") or {}
            path = _uri_to_path(params.get("textDocument", {}).get("uri", ""))
            self._reply(request_id, self._code_actions(path))
            return

        if request_id is not None:
            self._fail(request_id, -32601, f"Method not found: {method}")

    def _to_lsp(self, diagnostic: Diagnostic, source: SourceFile) -> Dict[str, Any]:
        return {
            "range": _range_for(source, Span(diagnostic.file, diagnostic.line,
                                             diagnostic.byte_column, 0)),
            "severity": 1 if diagnostic.is_error else 2,
            "code": diagnostic.option or diagnostic.category or "",
            "source": "fixcc",
            "message": diagnostic.message,
        }

    def _code_actions(self, path: str) -> List[Dict[str, Any]]:
        source = None
        try:
            source = SourceFile.load(path)
        except OSError:
            return []
        actions = []
        for diagnostic in self._cache.get(path, []):
            for fixit in diagnostic.fixits:
                actions.append({
                    "title": f"fixcc: {diagnostic.message.split(';')[0]}",
                    "kind": "quickfix",
                    "diagnostics": [self._to_lsp(diagnostic, source)],
                    "edit": {
                        "changes": {
                            _path_to_uri(path): [{
                                "range": _range_for(source, fixit.span),
                                "newText": fixit.text,
                            }]
                        }
                    },
                })
        return actions

    def serve(self) -> None:
        while True:
            try:
                message = self._read_message()
            except RpcError as exc:
                self._fail(None, exc.code, exc.message)
                continue
            if message is None:
                return
            try:
                self.handle(message)
            except RpcError as exc:
                self._fail(message.get("id"), exc.code, exc.message)
            if self._shutdown:
                return


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Entry point for ``fixcc lsp`` / ``fixcc-lsp``."""
    server = LanguageServer(sys.stdin.buffer, sys.stdout.buffer)
    try:
        server.serve()
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
