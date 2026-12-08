# Web3 Telegram News Bot v3.0

Public multi-user Telegram bot, with French/English language selection, `/start` menu,
channel registration, ownership-scoped channel management, pause/resume, statistics,
urgent-alert toggles, RSS aggregation, optional AI summaries, SQLite history and
duplicate prevention.

## Run
- Python 3.11+
- `pip install -r requirements.txt`
- Set `TELEGRAM_BOT_TOKEN` as an environment variable (never commit it).
- Optional AI variables: `AI_API_KEY`, `AI_BASE_URL`, `AI_MODEL`.
- Run `python bot.py`.

## Add a channel
1. Add the bot to the Telegram channel as administrator and allow it to post.
2. In the bot, send `/start` > Add a channel.
3. Send the channel @username or numeric chat ID.
4. The bot checks that it is an administrator before saving it.

## Hosting
This is a long-running polling worker. It needs a host that keeps a process running
and provides persistent disk for `web3bot.db`. Free hosts may sleep, limit runtime,
or erase local storage. GitHub Actions schedules are not a reliable replacement
for a continuously running Telegram polling bot. Check the current terms of the
chosen host. GitHub can store the source code; it does not itself provide a
permanent free always-on worker.

## Defaults
- 90 minutes between normal posts per channel
- 10 posts per UTC calendar day per channel
- scheduler checks feeds every 5 minutes
- urgent alerts can bypass the normal interval but still count toward daily limit
- supported categories: Bitcoin, Ethereum, DeFi, AI, regulation, security, markets, Web3

## Notes and limitations
- The language selected by a user is applied to channels they add.
- Per-channel interval and daily limit use environment defaults in this starter version;
  their editing controls are not yet exposed in the Telegram menu.
- Category filters currently default to all supported categories.
- Test with a private channel before inviting users.
- This is a starter implementation and should receive security, load and reliability
  testing before being offered publicly at scale.
