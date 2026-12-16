# Daily Uptime Bot

Checks a list of websites every day and posts a short up/down report to
Telegram, Discord and/or Slack. Runs for free on GitHub Actions - no server
needed, and it works even when your PC is off.

## What it does

- Reads sites from `sites.txt`
- Requests each page (follows redirects, 15 s timeout by default)
- Records HTTP status, response time, and the error type (timeout, DNS,
  SSL, refused...)
- Writes a dated report to `reports/` (also uploaded as a workflow artifact)
- Posts the same report to every chat webhook you configure
- Exits cleanly even if some sites are down (set `FAIL_ON_DOWN=true` to fail
  the run instead)

## Quick start

1. Create a new GitHub repository and push these files (or upload them via
   the web UI).
2. Edit `sites.txt` with your sites, one per line:

   ```
   My Site | https://example.com
   https://another-site.com
   ```

3. Set up at least one chat destination (below) and add the matching secrets
   to the repo: **Settings -> Secrets and variables -> Actions -> New
   repository secret**.
4. Open the **Actions** tab, select "Daily uptime check", and click
   **Run workflow** to test it immediately.
5. Done. It now runs every day at 13:00 UTC (8:00 AM EST / 9:00 AM EDT).

## Chat setup

You can configure more than one - the bot posts to every destination that
has secrets set. Unset ones are skipped.

### Telegram

1. In Telegram, message **@BotFather**, send `/newbot`, follow the prompts,
   and copy the token.
2. Message your new bot once (send "hi") so it can reply to you.
3. Get your chat id: message **@userinfobot** and it replies with your id.
   (For a group/channel, add the bot and use the group's id - often a
   negative number.)
4. Add secrets:
   - `TELEGRAM_BOT_TOKEN` = the BotFather token
   - `TELEGRAM_CHAT_ID` = your numeric chat id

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
cd uptime-bot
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
| `CHECK_TIMEOUT` | `15` | Seconds to wait per site |
| `FAIL_ON_DOWN` | unset | `true` = exit non-zero when any site is down (marks the workflow run as failed) |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | - | Telegram delivery |
| `DISCORD_WEBHOOK_URL` | - | Discord delivery |
| `SLACK_WEBHOOK_URL` | - | Slack delivery |

## Notes / limits

- A site counts as **up** if it answers with an HTTP status below 400.
  4xx/5xx, timeouts, DNS failures and SSL errors count as **down** and show
  the reason.
- Checks run in parallel (up to 8 at a time), so even a large list finishes
  quickly.
- Reports are kept as workflow artifacts for 30 days; raise `retention-days`
  in the workflow if you want longer history.
- This is a lightweight reachability check, not a full monitoring service -
  no alerting thresholds, retries or SLA guarantees.
