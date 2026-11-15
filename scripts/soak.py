"""Memory soak for MPC001-132: drive a running cerp at a steady rate and sample its resident memory.

    python scripts/soak.py --config cerp.yaml --hours 24 --rate 20 --tool im.describe_ticket --out soak.csv

Starts ``cerp serve`` as a child process, waits for ``/readyz``, then sends ``tools/call`` requests at
``--rate`` per second (default 20/s, NFR-2 for a small business) for ``--hours``. Every ``--sample``
seconds it records the child's resident set size. At the end it prints a verdict: after the warm-up
(first 10 % of the run) the growth of a least-squares line through the samples must stay under
``--max-growth-mb`` (default 20 MB) over the rest of the run. The CSV is the soak report.

RSS is read from ``/proc`` on Linux and with ``psutil`` elsewhere (install it for Windows soaks).
"""

from __future__ import annotations

import argparse
import csv
import http.client
import json
import os
import subprocess
import sys
import time
from pathlib import Path

PROTOCOL = "2026-07-28"


def rss_bytes(pid: int) -> int:
    status = Path(f"/proc/{pid}/status")
    if status.exists():
        for line in status.read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1]) * 1024
    import psutil  # type: ignore[import-not-found]  # noqa: PLC0415 - optional, only off Linux

    return int(psutil.Process(pid).memory_info().rss)


def slope_mb_per_run(samples: list[tuple[float, int]]) -> float:
    """Least-squares growth over the sampled span, in MB."""
    n = len(samples)
    if n < 2:  # noqa: PLR2004 - a line needs two points
        return 0.0
    xs = [t for t, _ in samples]
    ys = [r / 1e6 for _, r in samples]
    mx, my = sum(xs) / n, sum(ys) / n
    den = sum((x - mx) ** 2 for x in xs) or 1.0
    k = sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / den
    return k * (xs[-1] - xs[0])


def _call(conn: http.client.HTTPConnection, path: str, tool: str, token: str | None) -> int:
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
                "io.modelcontextprotocol/clientInfo": {"name": "soak", "version": "1"},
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
    if token:
        headers["Authorization"] = f"Bearer {token}"
    conn.request("POST", path, json.dumps(body), headers)
    resp = conn.getresponse()
    resp.read()
    return resp.status


def _wait_ready(conn: http.client.HTTPConnection, seconds: float = 30) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            conn.request("GET", "/readyz")
            r = conn.getresponse()
            r.read()
            if r.status == 200:  # noqa: PLR2004 - HTTP OK
                return True
        except OSError:
            conn.close()
        time.sleep(0.2)
    return False


def _drive(
    a: argparse.Namespace, conn: http.client.HTTPConnection, pid: int, token: str | None
) -> tuple[list[tuple[float, int]], int, int]:
    start = time.monotonic()
    end = start + a.hours * 3600
    next_sample = start
    samples: list[tuple[float, int]] = []
    calls = failures = 0
    interval = 1.0 / a.rate
    with a.out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["elapsed_s", "rss_bytes", "calls", "failures"])
        while (now := time.monotonic()) < end:
            if now >= next_sample:
                rss = rss_bytes(pid)
                samples.append((now - start, rss))
                w.writerow([round(now - start, 1), rss, calls, failures])
                f.flush()
                next_sample += a.sample
            try:
                if _call(conn, a.path, a.tool, token) != 200:  # noqa: PLR2004 - HTTP OK
                    failures += 1
            except OSError:
                failures += 1
                conn.close()
            calls += 1
            time.sleep(max(0.0, interval - (time.monotonic() - now)))
    return samples, calls, failures


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--config", type=Path)
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=7411)
    p.add_argument("--path", default="/mcp")
    p.add_argument("--tool", default="im.describe_ticket")
    p.add_argument("--hours", type=float, default=24.0)
    p.add_argument("--rate", type=float, default=20.0)
    p.add_argument("--sample", type=float, default=60.0)
    p.add_argument("--max-growth-mb", type=float, default=20.0)
    p.add_argument("--token-env", help="environment variable holding a bearer token")
    p.add_argument("--out", type=Path, default=Path("soak.csv"))
    a = p.parse_args(argv)
    token = os.environ.get(a.token_env) if a.token_env else None

    cmd = [sys.executable, "-m", "cerp", "serve", "--host", a.host, "--port", str(a.port)]
    if a.config:
        cmd += ["--config", str(a.config)]
    child = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603 - fixed argv
    try:
        conn = http.client.HTTPConnection(a.host, a.port, timeout=10)
        if not _wait_ready(conn):
            print("cerp did not become ready", file=sys.stderr)
            return 2
        samples, calls, failures = _drive(a, conn, child.pid, token)
        warm = samples[max(1, len(samples) // 10) :]
        growth = slope_mb_per_run(warm)
        ok = growth < a.max_growth_mb and failures == 0
        print(
            f"soak: {calls} calls, {failures} failures, {len(samples)} samples, growth after warm-up "
            f"{growth:.1f} MB (limit {a.max_growth_mb} MB): {'PASS' if ok else 'FAIL'}"
        )
        return 0 if ok else 1
    finally:
        child.terminate()
        child.wait(timeout=40)


if __name__ == "__main__":
    raise SystemExit(main())
