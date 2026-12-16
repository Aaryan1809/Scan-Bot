#!/usr/bin/env python3
"""
Daily uptime + port checker.

For every site in sites.txt:
  1. Makes an HTTP request and records status / response time / errors.
  2. Scans a list of common TCP ports on the site's host.

Writes a full report to reports/ and posts a compact summary to Telegram,
Discord and/or Slack (the full detail always goes to the reports/ file and
the GitHub Actions artifact).

Environment variables (all optional - set only the ones you use):
  TELEGRAM_BOT_TOKEN   Telegram bot token from @BotFather
  TELEGRAM_CHAT_ID     Telegram chat/user/channel id to post to
  DISCORD_WEBHOOK_URL  Discord channel webhook URL
  SLACK_WEBHOOK_URL    Slack incoming webhook URL

Optional settings:
  CHECK_TIMEOUT        Per-site HTTP timeout in seconds (default: 15)
  PORT_TIMEOUT         Per-port TCP timeout in seconds (default: 1.5)
  HTTP_WORKERS         Parallel HTTP checks (default: 32)
  PORT_WORKERS         Parallel port checks (default: 128)
  SITES_FILE           Alternative sites file (default: sites.txt)
  PORTS_FILE           Alternative ports file (default: ports.txt)
  FAIL_ON_DOWN         "true" to exit non-zero if any site is down
"""

from __future__ import annotations

import os
import socket
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

# Make emoji-safe output on Windows consoles as well as in CI.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = Path(__file__).resolve().parent
SITES_FILE = Path(os.getenv("SITES_FILE", str(ROOT / "sites.txt")))
PORTS_FILE = Path(os.getenv("PORTS_FILE", str(ROOT / "ports.txt")))
REPORT_DIR = ROOT / "reports"

USER_AGENT = "Mozilla/5.0 (compatible; UptimeChecker/1.0)"
TIMEOUT = float(os.getenv("CHECK_TIMEOUT", "15"))
PORT_TIMEOUT = float(os.getenv("PORT_TIMEOUT", "1.5"))
HTTP_WORKERS = int(os.getenv("HTTP_WORKERS", "32"))
PORT_WORKERS = int(os.getenv("PORT_WORKERS", "128"))
SLOW_MS = 3000  # mark a site "slow" above this response time

# For lists larger than this, chat gets a compact summary (down + slow only);
# the full per-site detail always goes to reports/.
DETAILED_LIMIT = 40
MAX_LIST_LINES = 80

# Used when ports.txt is missing or empty.
DEFAULT_PORTS = [
    22, 25, 53, 80, 110, 143, 443, 465, 587, 993, 995,
    1433, 3306, 3389, 5432, 6379, 8080, 8443,
]


@dataclass
class Site:
    label: str
    url: str


@dataclass
class Result:
    site: Site
    ok: bool
    status: int | None
    elapsed_ms: int | None
    error: str | None = None
    open_ports: list[int] | None = None


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

def load_sites(path: Path) -> list[Site]:
    """Read sites.txt: one per line, optional 'Label | URL' form, # comments."""
    sites: list[Site] = []
    if not path.exists():
        return sites
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "|" in line:
            label, url = (part.strip() for part in line.split("|", 1))
        else:
            label, url = line, line
        if not url.startswith(("http://", "https://")):
            url = "https://" + url
        sites.append(Site(label or url, url))
    return sites


def load_ports(path: Path) -> list[int]:
    """Read ports.txt: one port per line, commas/spaces allowed, # comments."""
    ports: set[int] = set()
    if path.exists():
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            for token in line.replace(",", " ").split():
                try:
                    port = int(token)
                except ValueError:
                    continue
                if 1 <= port <= 65535:
                    ports.add(port)
    return sorted(ports) or list(DEFAULT_PORTS)


# ---------------------------------------------------------------------------
# HTTP check
# ---------------------------------------------------------------------------

def _short(exc: Exception, limit: int = 160) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else exc.__class__.__name__
    return text[:limit]


def check_site(site: Site) -> Result:
    start = time.perf_counter()
    try:
        resp = requests.get(
            site.url,
            timeout=TIMEOUT,
            allow_redirects=True,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"},
        )
        elapsed_ms = int((time.perf_counter() - start) * 1000)
        if resp.status_code < 400:
            return Result(site, True, resp.status_code, elapsed_ms)
        return Result(site, False, resp.status_code, elapsed_ms,
                      f"HTTP {resp.status_code} \u00b7 {elapsed_ms} ms")
    except requests.exceptions.Timeout:
        return Result(site, False, None, None, f"timed out after {TIMEOUT:g}s")
    except requests.exceptions.SSLError as exc:
        return Result(site, False, None, None, f"SSL error: {_short(exc)}")
    except requests.exceptions.ConnectionError as exc:
        msg = str(exc)
        if "NameResolutionError" in msg or "getaddrinfo failed" in msg or \
                "Name or service not known" in msg:
            return Result(site, False, None, None, "DNS lookup failed")
        return Result(site, False, None, None, f"connection failed: {_short(exc)}")
    except requests.RequestException as exc:
        return Result(site, False, None, None, _short(exc))


# ---------------------------------------------------------------------------
# Port scan
# ---------------------------------------------------------------------------

def resolve_host(host: str) -> str | None:
    try:
        return socket.gethostbyname(host)
    except OSError:
        return None


def port_open(ip: str, port: int) -> bool:
    """True if a TCP connection to ip:port succeeds."""
    try:
        with socket.create_connection((ip, port), timeout=PORT_TIMEOUT):
            return True
    except OSError:
        return False


def scan_all_ports(results: list[Result], ports: list[int]) -> None:
    """Resolve every host once, then scan all (host, port) pairs in parallel."""
    targets: list[tuple[Result, str]] = []
    host_ips: dict[str, str | None] = {}

    for r in results:
        host = urlsplit(r.site.url).hostname
        if not host:
            r.open_ports = None
            continue
        if host not in host_ips:
            host_ips[host] = resolve_host(host)
        ip = host_ips[host]
        if not ip:
            r.open_ports = None  # could not resolve - nothing to scan
            continue
        r.open_ports = []
        targets.append((r, ip))

    if not targets or not ports:
        return

    max_workers = min(PORT_WORKERS, max(1, len(targets) * len(ports)))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {}
        for r, ip in targets:
            for port in ports:
                futures[pool.submit(port_open, ip, port)] = (r, port)
        for future in as_completed(futures):
            if future.result():
                result, port = futures[future]
                result.open_ports.append(port)

    for r, _ in targets:
        r.open_ports.sort()


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def _site_line(r: Result) -> str:
    if not r.ok:
        return f"\u274c {r.site.label} \u2014 {r.error}"
    if r.elapsed_ms is not None and r.elapsed_ms > SLOW_MS:
        return f"\u26a0\ufe0f {r.site.label} \u2014 {r.status} \u00b7 {r.elapsed_ms} ms (slow)"
    return f"\u2705 {r.site.label} \u2014 {r.status} \u00b7 {r.elapsed_ms} ms"


def _ports_line(r: Result, ports_checked: int) -> str | None:
    if r.open_ports is None:
        return None
    if r.open_ports:
        shown = ", ".join(str(p) for p in r.open_ports)
        return f"   \u2514 ports: {shown}  ({len(r.open_ports)}/{ports_checked} open)"
    return f"   \u2514 ports: none of {ports_checked} open"


def build_report(results: list[Result], ports_checked: int, detailed: bool) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    down = [r for r in results if not r.ok]
    up = len(results) - len(down)

    lines = [f"\U0001FA7A Uptime report \u2014 {now}", ""]
    summary = f"\u2705 {up} up"
    if down:
        summary += f"   \u274c {len(down)} down"
    summary += f"   ({len(results)} checked \u00b7 {ports_checked} ports scanned)"
    lines.append(summary)
    lines.append("")

    if not down and detailed:
        lines.append("All sites responded normally. \U0001F389")
        lines.append("")

    if detailed:
        for r in results:
            lines.append(_site_line(r))
            port_line = _ports_line(r, ports_checked)
            if port_line:
                lines.append(port_line)
        return "\n".join(lines)

    # Compact report for large lists: detail for problems only.
    if down:
        lines.append(f"DOWN ({len(down)}):")
        for r in down[:MAX_LIST_LINES]:
            lines.append(_site_line(r))
        if len(down) > MAX_LIST_LINES:
            lines.append(f"\u2026 and {len(down) - MAX_LIST_LINES} more (full list in reports/)")
        lines.append("")

    slow = [r for r in results if r.ok and r.elapsed_ms is not None
            and r.elapsed_ms > SLOW_MS]
    if slow:
        lines.append(f"SLOW (> {SLOW_MS // 1000}s):")
        for r in slow[:MAX_LIST_LINES]:
            lines.append(_site_line(r))
        if len(slow) > MAX_LIST_LINES:
            lines.append(f"\u2026 and {len(slow) - MAX_LIST_LINES} more (full list in reports/)")
        lines.append("")

    if not down and not slow:
        lines.append("All sites responded normally. \U0001F389")
        lines.append("")

    lines.append("(full per-site detail + open ports saved in reports/)")
    return "\n".join(lines)


def write_report(report: str) -> Path:
    REPORT_DIR.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    path = REPORT_DIR / f"uptime-{stamp}.txt"
    path.write_text(report + "\n", encoding="utf-8")
    (REPORT_DIR / "latest.txt").write_text(report + "\n", encoding="utf-8")
    return path


# ---------------------------------------------------------------------------
# Delivery
# ---------------------------------------------------------------------------

def chunk_text(text: str, limit: int) -> list[str]:
    """Split text into chunks of at most `limit` chars, preferring line breaks."""
    chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            chunks.append(current)
            current = ""
        current += line
    if current:
        chunks.append(current)
    return chunks or [""]


def post_json(url: str, payload: dict) -> bool:
    try:
        resp = requests.post(url, json=payload, timeout=30)
        if not resp.ok:
            print(f"  ! HTTP {resp.status_code} from {url.split('?')[0]}: "
                  f"{resp.text[:200]}", file=sys.stderr)
        return resp.ok
    except requests.RequestException as exc:
        print(f"  ! request failed for {url.split('?')[0]}: {exc}", file=sys.stderr)
        return False


def send_chunks(url: str, payload_fn, text: str, limit: int, delay: float) -> bool:
    ok = True
    for index, part in enumerate(chunk_text(text, limit)):
        if index:
            time.sleep(delay)  # stay under chat rate limits
        ok = post_json(url, payload_fn(part)) and ok
    return ok


def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"

    def payload(part: str) -> dict:
        return {"chat_id": chat_id, "text": part, "disable_web_page_preview": True}

    return send_chunks(url, payload, text, 4000, 0.4)


def send_discord(text: str) -> bool:
    url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        return False

    def payload(part: str) -> dict:
        return {"content": part, "allowed_mentions": {"parse": []}}

    return send_chunks(url, payload, text, 1900, 1.2)


def send_slack(text: str) -> bool:
    url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not url:
        return False
    return send_chunks(url, lambda part: {"text": part}, text, 3900, 1.0)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    sites = load_sites(SITES_FILE)
    if not sites:
        print(f"No sites configured in {SITES_FILE}", file=sys.stderr)
        return 2

    ports = load_ports(PORTS_FILE)

    print(f"Checking {len(sites)} site(s) at {SITES_FILE}...")
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=min(HTTP_WORKERS, len(sites))) as pool:
        results = list(pool.map(check_site, sites))

    print(f"Scanning {len(ports)} port(s) per host (up to {PORT_WORKERS} at once)...")
    scan_started = time.perf_counter()
    scan_all_ports(results, ports)
    scan_duration = time.perf_counter() - scan_started
    duration = time.perf_counter() - started

    full_report = build_report(results, len(ports), detailed=True)
    path = write_report(full_report)
    chat_report = build_report(results, len(ports), detailed=len(results) <= DETAILED_LIMIT)

    print()
    print(chat_report)
    print(f"\n({duration:.1f}s total, port scan took {scan_duration:.1f}s, "
          f"full report saved to {path})")

    delivered: list[str] = []
    if send_telegram(chat_report):
        delivered.append("Telegram")
    if send_discord(chat_report):
        delivered.append("Discord")
    if send_slack(chat_report):
        delivered.append("Slack")

    if delivered:
        print(f"Posted to: {', '.join(delivered)}")
    else:
        print("No chat webhook configured - report only saved locally.")

    down = sum(1 for r in results if not r.ok)
    if down and os.getenv("FAIL_ON_DOWN", "").lower() == "true":
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
