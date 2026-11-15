"""Throughput test for MPC001-131: 20 concurrent clients against a running cerp.

    python scripts/load.py --url http://127.0.0.1:7411/mcp --clients 20 --seconds 3600 \\
        --tool im.describe_ticket --token-env CERP_LOAD_TOKEN

Each client is a thread with its own HTTP connection that calls the given tools in turn as fast as the
server answers. At the end it prints calls/s, latency percentiles and the error rate, excluding deliberate
rate-limit rejections (HTTP 429), and exits non-zero unless throughput ≥ ``--min-rate`` (default 50/s) and
errors < ``--max-error`` (default 0.1 %). Run it while the web UI is in use, against a copy of the data.
Write tools can be added with ``--tool`` once they exist; use a test tenant for those.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import statistics
import sys
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlparse

PROTOCOL = "2026-07-28"
HTTP_OK, HTTP_TOO_MANY = 200, 429


@dataclass
class Tally:
    lock: threading.Lock = field(default_factory=threading.Lock)
    ok: int = 0
    errors: int = 0
    limited: int = 0
    latencies: list[float] = field(default_factory=list)

    def add(self, status: int, is_error: bool, seconds: float) -> None:
        with self.lock:
            if status == HTTP_TOO_MANY:
                self.limited += 1
            elif status != HTTP_OK or is_error:
                self.errors += 1
            else:
                self.ok += 1
                self.latencies.append(seconds)


def _request(tool: str) -> tuple[bytes, dict[str, str]]:
    body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool,
            "arguments": {},
            "_meta": {
                "io.modelcontextprotocol/protocolVersion": PROTOCOL,
                "io.modelcontextprotocol/clientCapabilities": {},
                "io.modelcontextprotocol/clientInfo": {"name": "load", "version": "1"},
            },
        },
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": PROTOCOL,
        "Mcp-Method": "tools/call",
        "Mcp-Name": tool,
    }
    return json.dumps(body).encode(), headers


def _client(url: str, tools: list[str], token: str | None, until: float, tally: Tally) -> None:
    u = urlparse(url)
    conn = http.client.HTTPConnection(u.hostname or "127.0.0.1", u.port or 80, timeout=30)
    i = 0
    while time.monotonic() < until:
        body, headers = _request(tools[i % len(tools)])
        if token:
            headers["Authorization"] = f"Bearer {token}"
        i += 1
        started = time.perf_counter()
        try:
            conn.request("POST", u.path or "/mcp", body, headers)
            resp = conn.getresponse()
            data = resp.read()
            is_error = resp.status == HTTP_OK and b'"isError":true' in data.replace(b" ", b"")
            tally.add(resp.status, is_error, time.perf_counter() - started)
        except OSError:
            tally.add(0, True, time.perf_counter() - started)
            conn.close()


def run(url: str, tools: list[str], clients: int, seconds: float, token: str | None) -> dict[str, float]:
    tally = Tally()
    until = time.monotonic() + seconds
    threads = [
        threading.Thread(target=_client, args=(url, tools, token, until, tally)) for _ in range(clients)
    ]
    started = time.monotonic()
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.monotonic() - started
    total = tally.ok + tally.errors
    lat = sorted(tally.latencies) or [0.0]
    return {
        "calls": float(total),
        "rate": total / elapsed if elapsed else 0.0,
        "error_rate": tally.errors / total if total else 1.0,
        "rate_limited": float(tally.limited),
        "p50_ms": statistics.median(lat) * 1000,
        "p95_ms": lat[int(len(lat) * 0.95) - 1 if len(lat) > 1 else 0] * 1000,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default="http://127.0.0.1:7411/mcp")
    p.add_argument("--tool", action="append", dest="tools")
    p.add_argument("--clients", type=int, default=20)
    p.add_argument("--seconds", type=float, default=3600)
    p.add_argument("--min-rate", type=float, default=50.0)
    p.add_argument("--max-error", type=float, default=0.001)
    p.add_argument("--token-env")
    a = p.parse_args(argv)
    token = os.environ.get(a.token_env) if a.token_env else None
    r = run(a.url, a.tools or ["im.describe_ticket"], a.clients, a.seconds, token)
    ok = r["rate"] >= a.min_rate and r["error_rate"] < a.max_error
    print(
        f"load: {r['calls']:.0f} calls, {r['rate']:.1f}/s, errors {r['error_rate']:.3%}, "
        f"rate-limited {r['rate_limited']:.0f}, p50 {r['p50_ms']:.1f} ms, p95 {r['p95_ms']:.1f} ms: "
        f"{'PASS' if ok else 'FAIL'}"
    )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
