# Configuration

English | [العربية](../ar/configuration.md)

Settings are read from environment variables at startup. The bot looks for a `.env` file in the directory it was started from, then in each parent directory, and loads the first one it finds. Variables already set in the environment take precedence over the file.

Every value is checked before the bot starts, and an invalid value stops startup with a message that names the variable. Nothing is corrected or ignored silently. These are rejected:

- A token that does not look like one from BotFather.
- An empty `DB_PATH` or `:memory:`, since every link would be lost on restart.
- A number outside the range listed in the tables below, as well as `nan` and `inf`.
- An unrecognised word in a boolean variable.
- An unknown time zone.
- A link that does not start with `https://`, `http://` or `tg://`, or has nothing after it.

Some values are also checked against each other:

- `PENDING_MAX_AGE` must be at least `DELETE_AFTER` plus `DELETE_BACKOFF_MAX`, otherwise a deletion would be given up before it is due.
- `DELETE_MAX_RETRIES` cannot be larger than `PENDING_MAX_ATTEMPTS`.
- `DELETE_BACKOFF_BASE` cannot be larger than `DELETE_BACKOFF_MAX`.

Boolean variables accept `true`, `yes`, `on` or `1`, and `false`, `no`, `off` or `0`.

## Basics

| Variable | Default | Range | Description |
|---|---|---|---|
| `BOT_TOKEN` | | | Bot token from BotFather, required |
| `DB_PATH` | `bot.db` | | Database file. Its directory is created if missing, and the file permissions are set to 600 on every start |
| `DELETE_AFTER` | `5` | 1 to 169200 | Seconds before a delivered copy is deleted. The maximum is 47 hours, because Telegram does not allow deleting after 48 |
| `PROTECT_CONTENT` | `false` | | Whether "قفل الحفظ والتوجيه" (lock saving and forwarding) starts on when creating a link. Each link keeps its own choice, which the owner can change from "روابطي". Links made before this setting existed per link follow its current value |
| `NOTIFY_OPENS` | `true` | | Tell the owner, with the opener's name, every time someone opens one of their links |
| `TIMEZONE` | server time | | Time zone used to display dates, for example `Asia/Baghdad`. Inside Docker the server time is UTC, so set it there |
| `DEVELOPER_URL` | `https://t.me/PZWPp` | | Link behind the "تواصل" (contact) button. Set `DEVELOPER_URL=` to an empty value to hide the button |
| `LOG_LEVEL` | `INFO` | | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. With `DEBUG`, python-telegram-bot stays at `INFO`, because its debug logs contain the token and message contents. The scheduler is always kept at `WARNING` |
| `HEALTH_FILE` | | | File the bot writes its time to every 30 seconds, read by the `linkbot-health` command. The Docker image sets it to `/data/heartbeat` |

## Limits

A value of `0` for the link, delivery and notice limits means no limit.

| Variable | Default | Range | Description |
|---|---|---|---|
| `MAX_LINKS_PER_USER` | `10000` | 0 and up | Maximum active links per user |
| `MAX_LINKS_PER_DAY` | `1000` | 0 and up | Maximum links a user can create in 24 hours |
| `DELIVERY_LIMIT` | `10` | 0 to 10000 | How many links a user can open within the window |
| `DELIVERY_WINDOW` | `60` | 1 to 86400 | Window length in seconds |
| `NOTICE_LIMIT` | `20` | 0 to 10000 | How many open notices an owner gets within the window. Opens beyond that are summed up in one message at the end of the window |
| `NOTICE_WINDOW` | `60` | 1 to 86400 | Window length in seconds |
| `AWAITING_TIMEOUT` | `3600` | 60 to 604800 | Seconds after the last interaction before the bot stops waiting for content after "create link" |
| `ALBUM_WAIT` | `1` | 0.01 to 10 | Seconds with no new item before an album is considered complete |
| `TOKEN_BYTES` | `16` | 16 to 32 | Length of the random token in bytes |
| `LINKS_PAGE_SIZE` | `8` | 1 to 20 | Links per page |

## Deletion and retries

| Variable | Default | Range | Description |
|---|---|---|---|
| `DELETE_MAX_RETRIES` | `3` | 1 to 100 | Delete attempts before the job is handed to the sweeper |
| `DELETE_BACKOFF_BASE` | `15` | 1 to 3600 | First delay between attempts in seconds, doubling after that. Cannot exceed `DELETE_BACKOFF_MAX` |
| `DELETE_BACKOFF_MAX` | `300` | 1 to 86400 | Longest delay between two attempts |
| `PENDING_MAX_ATTEMPTS` | `12` | 1 to 1000 | Total attempts before a message is given up |
| `PENDING_MAX_AGE` | `172800` | 60 to 172800 | Age of a row before it is given up |
| `SWEEP_INTERVAL` | `60` | 10 to 3600 | How often the sweeper runs, in seconds |
| `SWEEP_GRACE` | `60` | 0 to 3600 | How late a row must be before the sweeper picks it up |
| `SWEEP_BATCH` | `200` | 1 to 1000 | Maximum rows per sweep |
| `SWEEP_PAUSE` | `0.05` | 0 to 1 | Short pause between deletes |
| `RECOVERY_LIMIT` | `500` | 0 to 100000 | Rows scheduled directly at startup; the rest are left to the sweeper |
| `CLOCK_SKEW_GRACE` | `60` | 0 to 3600 | Margin for server clock changes during recovery |

## Sending

| Variable | Default | Range | Description |
|---|---|---|---|
| `SEND_TIMEOUT` | `60` | 5 to 600 | Read and write timeout for every request to Telegram, including content delivery. A longer timeout makes it less likely that a copy arrives without the bot learning its message id |
| `SEND_MAX_RETRIES` | `2` | 0 to 10 | Resend attempts when Telegram's rate limit is hit |
| `SEND_RETRY_CAP` | `30` | 0 to 600 | If Telegram asks for a longer wait than this, the bot does not wait and asks the user to try later. A one-time link stays valid in that case. If you raise this or `SEND_TIMEOUT` a lot, raise the stop timeout in Docker or systemd too |

## Cleanup

| Variable | Default | Range | Description |
|---|---|---|---|
| `DISABLED_RETENTION_DAYS` | `30` | 0 to 3650 | Days before the record of a disabled or used link is deleted. The content itself is wiped the moment the link is disabled; this record holds no content, only the token, owner, content type, link type and timestamps. `0` keeps the record |
| `SESSION_MAX_AGE` | `86400` | 60 to 31536000 | Age of an idle session before it is deleted |
| `HOUSEKEEPING_INTERVAL` | `3600` | 60 to 86400 | How often cleanup runs, in seconds |
