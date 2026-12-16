#!/usr/bin/env python3
"""
Daily uptime + port checker.

For every site in sites.txt:
  1. Makes an HTTP request and records status / response time / errors.
  2. Scans a list of common TCP ports on the site's host.

Writes a report to reports/ and optionally posts it to Telegram, Discord
and/or Slack.

Environment variables (all optional - set only the ones you use):
  TELEGRAM_BOT_TOKEN   Telegram bot token from @BotFather
  TELEGRAM_CHAT_ID     Telegram chat/user/channel id to post to
  DISCORD_WEBHOOK_URL  Discord channel webhook URL
  SLACK_WEBHOOK_URL    Slack incoming webhook URL

Optional settings:
  CHECK_TIMEOUT        Per-site HTTP timeout in seconds (default: 15)
  PORT_TIMEOUT         Per-port TCP timeout in seconds (default: 1.5)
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
SITES_FILE = ROOT / "sites.txt"
PORTS_FILE = ROOT / "ports.txt"
REPORT_DIR = ROOT / "reports"

USER_AGENT = "Mozilla/5.0 (compatible; UptimeChecker/1.0)"
TIMEOUT = float(os.getenv("CHECK_TIMEOUT", "15"))
PORT_TIMEOUT = float(os.getenv("PORT_TIMEOUT", "1.5"))
MAX_WORKERS = 8
SLOW_MS = 3000  # mark a site "slow" above this response time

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
    for raw in path.read_text(encoding="utf-8").splitlines():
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
        for raw in path.read_text(encoding="utf-8").splitlines():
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

def port_open(host: str, port: int) -> bool:
    """True if a TCP connection to host:port succeeds."""
    try:
        with socket.create_connection((host, port), timeout=PORT_TIMEOUT):
            return True
    except OSError:
        return False


def scan_ports(host: str, ports: list[int]) -> list[int]:
    open_ports: list[int] = []
    with ThreadPoolExecutor(max_workers=min(32, len(ports))) as pool:
        futures = {pool.submit(port_open, host, p): p for p in ports}
        for future in as_completed(futures):
            if future.result():
                open_ports.append(futures[future])
    return sorted(open_ports)


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

def build_report(results: list[Result], ports_checked: int) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    down = [r for r in results if not r.ok]
    up = len(results) - len(down)

    lines = [f"\U0001FA7A Uptime report \u2014 {now}", ""]
    summary = f"\u2705 {up} up"
    if down:
        summary += f"   \u274c {len(down)} down"
    summary += f"   ({len(results)} checked)"
    lines.append(summary)
    lines.append("")

    for r in results:
        if not r.ok:
            lines.append(f"\u274c {r.site.label} \u2014 {r.error}")
        elif r.elapsed_ms is not None and r.elapsed_ms > SLOW_MS:
            lines.append(f"\u26a0\ufe0f {r.site.label} \u2014 {r.status} \u00b7 {r.elapsed_ms} ms (slow)")
        else:
            lines.append(f"\u2705 {r.site.label} \u2014 {r.status} \u00b7 {r.elapsed_ms} ms")

        if r.open_ports is not None:
            if r.open_ports:
                shown = ", ".join(str(p) for p in r.open_ports)
                lines.append(f"   \u2514 ports: {shown}  ({len(r.open_ports)}/{ports_checked} open)")
            else:
                lines.append(f"   \u2514 ports: none of {ports_checked} open")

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


def send_telegram(text: str) -> bool:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    ok = True
    for part in chunk_text(text, 4000):
        ok = post_json(url, {
            "chat_id": chat_id,
            "text": part,
            "disable_web_page_preview": True,
        }) and ok
    return ok


def send_discord(text: str) -> bool:
    url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url:
        return False
    ok = True
    for part in chunk_text(text, 1900):
        ok = post_json(url, {
            "content": part,
            "allowed_mentions": {"parse": []},
        }) and ok
    return ok


def send_slack(text: str) -> bool:
    url = os.getenv("SLACK_WEBHOOK_URL", "").strip()
    if not url:
        return False
    ok = True
    for part in chunk_text(text, 3900):
        ok = post_json(url, {"text": part}) and ok
    return ok


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    sites = load_sites(SITES_FILE)
    if not sites:
        print(f"No sites configured in {SITES_FILE}", file=sys.stderr)
        return 2

    ports = load_ports(PORTS_FILE)

    print(f"Checking {len(sites)} site(s)...")
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(sites))) as pool:
        results = list(pool.map(check_site, sites))

    print(f"Scanning {len(ports)} port(s) per host...")
    scan_started = time.perf_counter()
    for r in results:
        if r.error and "DNS lookup failed" in r.error:
            continue  # hostname does not resolve, so there is nothing to scan
        host = urlsplit(r.site.url).hostname
        if host:
            r.open_ports = scan_ports(host, ports)
    scan_duration = time.perf_counter() - scan_started
    duration = time.perf_counter() - started

    report = build_report(results, len(ports))
    path = write_report(report)

    print()
    print(report)
    print(f"\n({duration:.1f}s total, port scan took {scan_duration:.1f}s, "
          f"report saved to {path})")

    delivered: list[str] = []
    if send_telegram(report):
        delivered.append("Telegram")
    if send_discord(report):
        delivered.append("Discord")
    if send_slack(report):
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
