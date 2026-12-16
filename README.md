# Daily Uptime + Port Bot

Checks a list of websites every day (up/down, response time, open TCP ports)
and posts a short report to Telegram, Discord and/or Slack. Runs for free on
GitHub Actions - no server needed, and it works even when your PC is off.

## What it does

- Reads sites from `sites.txt`
- Requests each page (follows redirects, 15 s timeout by default)
- Records HTTP status, response time, and the error type (timeout, DNS,
  SSL, refused...)
- Scans a list of common TCP ports (from `ports.txt`) on each site's host
- Writes a dated report to `reports/` (also uploaded as a workflow artifact)
- Posts the same report to every chat webhook you configure
- Exits cleanly even if some sites are down (set `FAIL_ON_DOWN=true` to fail
  the run instead)

Example report:

```
🩺 Uptime report — 2026-12-16 13:00 UTC

✅ 2 up   ❌ 1 down   (3 checked)

✅ Google — 200 · 1298 ms
   └ ports: 80, 443  (2/18 open)
✅ GitHub — 200 · 776 ms
   └ ports: 22, 80, 443  (3/18 open)
❌ Example — DNS lookup failed
```

## Quick start

1. Create a new GitHub repository and push these files (or upload them via
   the web UI).
2. Edit `sites.txt` with your sites, one per line:

   ```
   My Site | https://example.com
   https://another-site.com
   ```

3. Edit `ports.txt` if you want different ports checked (defaults: common
   web/mail/database ports - see the file).
4. Add your chat secrets (see below) under the repo's
   **Settings -> Secrets and variables -> Actions**.
5. Open the **Actions** tab, select "Daily uptime check", and click
   **Run workflow** to test it immediately.
6. Done. It now runs every day at 13:00 UTC (8:00 AM EST / 9:00 AM EDT).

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

## Changing the schedule

Edit the cron line in `.github/workflows/uptime.yml`:

```yaml
- cron: "0 13 * * *"   # minute hour day-of-month month day-of-week (UTC)
```

Examples:

- `0 13 * * *` - daily at 13:00 UTC
- `30 7 * * 1-5` - weekdays at 07:30 UTC
- `0 */6 * * *` - every 6 hours

Note: GitHub's scheduler can be delayed by several minutes (rarely more) at
busy times; it is not a hard real-time guarantee.

## Running locally

```powershell
cd "C:\Users\GAMING 3\Documents\Coding_Files\Claude Code\opencode\uptime-bot"
python -m pip install -r requirements.txt
python uptime_checker.py
```

Without any env vars it just prints the report and writes `reports/`. To
post to chat locally:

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
| `FAIL_ON_DOWN` | unset | `true` = exit non-zero when any site is down (marks the workflow run as failed) |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | - | Telegram delivery |
| `DISCORD_WEBHOOK_URL` | - | Discord delivery |
| `SLACK_WEBHOOK_URL` | - | Slack delivery |

## Notes / limits

- A site counts as **up** if it answers with an HTTP status below 400.
  4xx/5xx, timeouts, DNS failures and SSL errors count as **down** and show
  the reason.
- Port scan: a "port is open" means a TCP connection succeeded. A closed or
  filtered port simply does not appear in the list. Scanning 18 ports per
  host takes a couple of seconds.
- **Only scan hosts you own or are authorized to test.** Port scanning
  third-party servers may violate their terms of service and can make
  firewalls/IDS flag your GitHub runner's IP.
- Checks run in parallel (up to 8 at a time), so even a large list finishes
  quickly.
- Reports are kept as workflow artifacts for 30 days; raise `retention-days`
  in the workflow if you want longer history.
- This is a lightweight reachability check, not a full monitoring service -
  no alerting thresholds, retries or SLA guarantees.
