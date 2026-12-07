"""Standard-library ThreadingHTTPServer exposing hydraulic hose rewrite and dictionary APIs."""

from __future__ import annotations

import argparse
import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from hydraulic_hose_query.cli import HoseQueryOrchestrator
from hydraulic_hose_query.core import RevisionConflictError

REGISTERED_ROUTES = (
    {"method": "GET", "path": "/healthz", "description": "Service health and active dictionary config_hash"},
    {"method": "GET", "path": "/routes", "description": "List registered HTTP endpoints"},
    {"method": "POST", "path": "/api/v1/hose/rewrite", "description": "Rewrite mixed imperial/metric hose query"},
    {"method": "POST", "path": "/api/v1/hose/substitutes", "description": "Gate-approved emergency-repair substitutes"},
    {"method": "POST", "path": "/api/v1/hose/dict/deploy", "description": "Optimistic-lock dictionary publish"},
    {"method": "POST", "path": "/api/v1/hose/dict/rollback", "description": "Optimistic-lock dictionary rollback"},
    {"method": "GET", "path": "/api/v1/hose/audit/recent", "description": "Fetch recent audit vouchers and summary"},
)


class HoseHttpServer(ThreadingHTTPServer):
    """ThreadingHTTPServer bound to a synchronized HoseQueryOrchestrator runtime."""

    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], orchestrator: HoseQueryOrchestrator) -> None:
        self.orchestrator = orchestrator
        self.lock = threading.RLock()
        super().__init__(server_address, HoseRequestHandler)


class HoseRequestHandler(BaseHTTPRequestHandler):
    """JSON HTTP request handler for hydraulic hose query rewrite and dictionary control."""

    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length", "0")
        length = int(raw_len)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object")
        return data

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        srv: HoseHttpServer = self.server  # type: ignore[assignment]
        if parsed.path == "/healthz":
            with srv.lock:
                state = srv.orchestrator.deploy_service.current_state().to_dict()
            self._send_json(HTTPStatus.OK, {"status": "ok", "active_edition": state})
            return

        if parsed.path == "/routes":
            self._send_json(HTTPStatus.OK, {"routes": list(REGISTERED_ROUTES)})
            return

        if parsed.path == "/api/v1/hose/audit/recent":
            params = parse_qs(parsed.query)
            limit = int(params.get("limit", ["20"])[0])
            with srv.lock:
                summary = srv.orchestrator.journal.get_summary(limit=limit).to_dict()
                records = srv.orchestrator.journal.recent_audits(limit=limit)
            self._send_json(
                HTTPStatus.OK,
                {"summary": summary, "recent_audits": records},
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        srv: HoseHttpServer = self.server  # type: ignore[assignment]
        try:
            body = self._read_json_body()
        except Exception as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Invalid JSON body: {exc}"})
            return

        if parsed.path == "/api/v1/hose/rewrite":
            raw_query = body.get("raw_query")
            if not isinstance(raw_query, str) or not raw_query.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "raw_query must be a non-empty string"})
                return
            try:
                with srv.lock:
                    result = srv.orchestrator.process_query(
                        raw_query=raw_query,
                        zone_id=str(body.get("zone_id", "mine-shanxi-01")),
                        query_id=str(body.get("query_id", "HTTP-QUERY")),
                        timestamp_utc=body.get("timestamp_utc", "2026-12-05T12:00:00Z"),
                        override_logits=body.get("override_logits"),
                    )
                self._send_json(HTTPStatus.OK, result)
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if parsed.path == "/api/v1/hose/substitutes":
            raw_query = body.get("raw_query")
            if not isinstance(raw_query, str) or not raw_query.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "raw_query must be a non-empty string"})
                return
            try:
                with srv.lock:
                    result = srv.orchestrator.process_query(
                        raw_query=raw_query,
                        zone_id=str(body.get("zone_id", "mine-shanxi-01")),
                        query_id=str(body.get("query_id", "HTTP-SUBSTITUTE")),
                        timestamp_utc=body.get("timestamp_utc", "2026-12-05T12:00:00Z"),
                        override_logits=body.get("override_logits"),
                    )
                self._send_json(HTTPStatus.OK, result["substitute_result"])
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if parsed.path == "/api/v1/hose/dict/deploy":
            edition_id = body.get("edition_id")
            if not isinstance(edition_id, str) or not edition_id.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "edition_id is required"})
                return
            try:
                with srv.lock:
                    result = srv.orchestrator.deploy_dictionary(
                        edition_id=edition_id,
                        operator=str(body.get("operator", "api-operator")),
                        expected_revision=body.get("expected_revision"),
                        extra_edges=body.get("extra_edges"),
                        extra_windows=body.get("extra_windows"),
                        reason=str(body.get("reason", "api dictionary publish")),
                    )
                self._send_json(HTTPStatus.OK, result)
            except RevisionConflictError as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if parsed.path == "/api/v1/hose/dict/rollback":
            target_id = body.get("target_edition_id")
            if not isinstance(target_id, str) or not target_id.strip():
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "target_edition_id is required"})
                return
            try:
                with srv.lock:
                    result = srv.orchestrator.rollback_dictionary(
                        target_edition_id=target_id,
                        operator=str(body.get("operator", "api-oncall")),
                        expected_revision=body.get("expected_revision"),
                        reason=str(body.get("reason", "api dictionary rollback")),
                    )
                self._send_json(HTTPStatus.OK, result)
            except RevisionConflictError as exc:
                self._send_json(HTTPStatus.CONFLICT, {"error": str(exc)})
            except KeyError as exc:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": f"Unknown route: {parsed.path}"})


def create_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: str | None = None,
) -> HoseHttpServer:
    orchestrator = HoseQueryOrchestrator(db_path=db_path)
    return HoseHttpServer((host, port), orchestrator)


def main() -> int:
    parser = argparse.ArgumentParser(prog="hydraulic_hose_query.server")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--db-path", default=None)
    args = parser.parse_args()
    server = create_server(host=args.host, port=args.port, db_path=args.db_path)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
