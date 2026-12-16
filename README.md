# Daily Uptime + Port Bot

Checks **1,500 websites** every day (up/down, response time, open TCP ports)
and posts a summary to Telegram, Discord and/or Slack. Runs for free on
GitHub Actions - no server needed, and it works even when your PC is off.

## What it does

- Reads sites from `sites.txt` (1,500 sites: governments, universities,
  news, companies, finance from around the world, plus the Majestic Million
  top-site ranking)
- Requests each page (follows redirects, 15 s timeout by default)
- Records HTTP status, response time, and the error type (timeout, DNS,
  SSL, refused...)
- Scans a list of common TCP ports (from `ports.txt`) on each site's host
- Writes a **full** report to `reports/` (uploaded as a workflow artifact)
- Posts a **compact** summary to chat for big lists - problems only (down +
  slow sites); the full detail always goes to the report file
- Exits cleanly even if some sites are down (set `FAIL_ON_DOWN=true` to fail
  the run instead)

Example compact chat report (large lists):

```
🩺 Uptime report — 2026-12-16 13:00 UTC

✅ 1320 up   ❌ 180 down   (1500 checked · 18 ports scanned)

DOWN (180):
❌ https://example.com — DNS lookup failed
❌ https://somebank.com — HTTP 503 · 2411 ms
...

SLOW (> 3s):
⚠️ https://usa.gov — 200 · 5244 ms (slow)
...

(full per-site detail + open ports saved in reports/)
```

Example detailed report (small lists, <= 40 sites):

```
✅ GitHub — 200 · 776 ms
   └ ports: 22, 80, 443  (3/18 open)
```

## Quick start

1. Create a new GitHub repository and push these files (or upload them via
   the web UI).
2. Edit `sites.txt` if you want a different list, and `ports.txt` for
   different ports.
3. Add your chat secrets (see below) under the repo's
   **Settings -> Secrets and variables -> Actions**.
4. Open the **Actions** tab, select "Daily uptime check", and click
   **Run workflow** to test it immediately.
5. Done. It now runs every day at 13:00 UTC (8:00 AM EST / 9:00 AM EDT).

## Adding the secrets (exact steps)

1. Open your repository page in a desktop browser:
   `https://github.com/<your-username>/<repo-name>`
2. On the repository's top menu (Code, Issues, Pull requests...), click
   **Settings**. (This is the repo settings, NOT your account settings.)
3. In the left sidebar, scroll down to the **Security** section and click
   **Secrets and variables**, then **Actions**.
   Direct link: `https://github.com/<your-username>/<repo-name>/settings/secrets/actions`
4. Click the green **New repository secret** button (top right).
5. Fill in:
   - **Name:** `TELEGRAM_BOT_TOKEN`
   - **Secret:** paste your BotFather token
   Then click **Add secret**.
6. Click **New repository secret** again and add:
   - **Name:** `TELEGRAM_CHAT_ID`
   - **Secret:** paste your numeric chat id
   Then click **Add secret**.

Secrets are write-only: you can add, update or delete them, but the value
itself can never be viewed again. Do not paste them into any file.

If the **Settings** tab is missing: the repo is not yours (you need admin
access), or you are on the GitHub mobile app - use a desktop browser.

## Chat setup

You can configure more than one - the bot posts to every destination that
has secrets set. Unset ones are skipped.

### Telegram

1. In Telegram, message **@BotFather**, send `/newbot`, follow the prompts,
   and copy the token. That token is `TELEGRAM_BOT_TOKEN`.
2. Message your new bot once (send "hi") so it can reply to you.
3. Get your chat id: message **@userinfobot** and it replies with your id.
   That number is `TELEGRAM_CHAT_ID`. (For a group/channel, add the bot and
   use the group's id - often a negative number.)

### Discord

1. Server settings -> **Integrations -> Webhooks -> New Webhook**, pick the
   channel, copy the URL.
2. Add secret `DISCORD_WEBHOOK_URL`.

### Slack

1. Create an app at https://api.slack.com/apps -> **Incoming Webhooks** ->
   activate -> **Add New Webhook to Workspace**, pick a channel, copy the URL.
2. Add secret `SLACK_WEBHOOK_URL`.

## Running locally

```powershell
cd "C:\Users\GAMING 3\Documents\Coding_Files\Claude Code\opencode\uptime-bot"
python -m pip install -r requirements.txt   # first time only
python uptime_checker.py
```

A full 1,500-site run takes roughly **10-15 minutes** (it makes ~27,000 port
checks). You will see the progress lines, then the compact summary, and the
full per-site report is written to `reports\latest.txt` - open that file to
see every site with its open ports.

Faster test run with a smaller list (keeps `sites.txt` untouched):

```powershell
$env:SITES_FILE = "C:\path\to\small-list.txt"
python uptime_checker.py
```

To post to chat locally, set the same variables first:

```powershell
$env:TELEGRAM_BOT_TOKEN = "..."
$env:TELEGRAM_CHAT_ID = "..."
python uptime_checker.py
```

## Settings

| Env var | Default | Meaning |
|---|---|---|
| `CHECK_TIMEOUT` | `15` | Seconds to wait per site (HTTP) |
| `PORT_TIMEOUT` | `1.5` | Seconds to wait per scanned port |
| `HTTP_WORKERS` | `32` | Pages checked in parallel |
| `PORT_WORKERS` | `128` | Ports checked in parallel |
| `SITES_FILE` | `sites.txt` | Alternative sites file |
| `PORTS_FILE` | `ports.txt` | Alternative ports file |
| `FAIL_ON_DOWN` | unset | `true` = exit non-zero when any site is down |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | - | Telegram delivery |
| `DISCORD_WEBHOOK_URL` | - | Discord delivery |
| `SLACK_WEBHOOK_URL` | - | Slack delivery |

## Changing the schedule

Edit the cron line in `.github/workflows/uptime.yml`:

```yaml
- cron: "0 13 * * *"   # minute hour day-of-month month day-of-week (UTC)
```

Note: GitHub's scheduler can be delayed by several minutes at busy times.

## Notes / limits

- A site counts as **up** if it answers with an HTTP status below 400.
  4xx/5xx (including 403s from bot-blocking firewalls), timeouts, DNS
  failures and SSL errors count as **down** and show the reason.
- Port scan: "open" means a TCP connection succeeded. Closed/filtered ports
  do not appear. Some networks/proxies accept connections on many ports and
  can inflate results; GitHub runners behave differently from your home
  network.
- **Only scan hosts you own or are authorized to test.** Port scanning
  third-party servers may violate their terms of service and can make
  firewalls/IDS flag your runner's IP.
- Reports are kept as workflow artifacts for 30 days; raise
  `retention-days` in the workflow if you want longer history.
- Public repositories get free GitHub Actions minutes, so a daily scan costs
  nothing.
- This is a lightweight reachability check, not a full monitoring service -
  no alerting thresholds, retries or SLA guarantees.
