# linkbot

English | [العربية](README.ar.md)

A Telegram bot that turns any message into a link. Whoever opens the link gets a copy of the content, and the bot deletes that copy from their chat a few seconds later.

There are two kinds of links:

- **Permanent:** works for everyone who opens it until the owner disables it.
- **One-time:** the first click disables it and receives the content, then the content is wiped from the database. Anyone who clicks afterwards is told the link was already used.

Each link can lock saving and forwarding, so the person who opens it cannot keep or pass on the copy from inside Telegram. The owner picks this when creating the link and can change it later.

After sending the content, the owner can send a short name to tell the link apart, or tap "إنشاء" (create) to skip it. The name shows in "روابطي" (my links) and in open notices, and each link's page shows how many times other people opened it.

Whenever someone opens a link, the owner gets a short notice with that person's name and buttons to open a chat with them, mute that link, or dismiss the notice. The chat button is missing when the person's privacy settings forbid it and they have no username. For a one-time link the notice also confirms that the link is disabled and its content wiped. If a link is opened faster than the owner can read, notices pause and a single message later says how many opens were left out.

It handles text, photos, live photos, videos, audio, voice messages, animations, video notes, stickers and files, and whole albums of up to ten items, which arrive as an album. Along with the content it keeps:

- text formatting and links, including links hidden behind words;
- link preview settings, such as a hidden, small or large preview, or one shown above the text;
- link buttons under a forwarded channel post; other kinds of button only work in their own channel and are dropped, and if Telegram refuses a link button the content is sent without it;
- captions, media spoilers and captions placed above the media;
- video covers and start timestamps;
- Premium custom emoji, as long as the bot's owner has Telegram Premium. Otherwise Telegram turns them into regular emoji.

Disabling any link wipes its content from the database right away, and so does using up a one-time link. `/forget` wipes all of a user's links. The wipe is real at the file level, not just hidden: the bot overwrites deleted data with zeros and truncates the WAL file after every wipe.

The bot's interface is in Arabic.

## Running it

Requires Python 3.11 or newer.

```bash
python -m venv .venv
source .venv/bin/activate
pip install --require-hashes -r requirements.lock -r requirements-build.lock
pip install --no-deps --no-build-isolation .
cp .env.example .env
```

Put your bot token in `.env`, then:

```bash
linkbot
```

Or with Docker:

```bash
cp .env.example .env
docker compose up -d
```

The database is created on first start and upgraded automatically when you update the bot.

## Configuration

Everything is read from environment variables or from a `.env` file. Only `BOT_TOKEN` is required; everything else has sensible defaults. The full list is in the [configuration guide](docs/en/configuration.md).

The ones you are most likely to change:

| Variable | Default | |
|---|---|---|
| `DELETE_AFTER` | `5` | Seconds before a copy is deleted |
| `PROTECT_CONTENT` | `false` | Whether "قفل الحفظ والتوجيه" (lock saving and forwarding) starts on for new links |
| `DB_PATH` | `bot.db` | Database location |
| `TIMEZONE` | server time | For example `Asia/Baghdad` |

## Commands

- `/start` main screen
- `/links` your active links
- `/disable <token or link>` disable a link
- `/forget` delete all your links and their content from the bot
- `/help` short explanation

## Development

```bash
pip install --require-hashes -r requirements-dev.lock -r requirements-build.lock
pip install --no-deps --no-build-isolation -e .

ruff check .
ruff format .
mypy
coverage run -m pytest && coverage report
```

The tests drive the real handlers through python-telegram-bot against a fake Telegram server, so they need no token and no network. Before a release, go through the [manual test checklist](docs/en/manual-testing.md) with a real bot.

To run the checks automatically before every commit:

```bash
pip install pre-commit
pre-commit install
```

The `requirements*.lock` files pin every library with its hash, including the build backend. After changing dependencies in `pyproject.toml`, regenerate them:

```bash
uv pip compile pyproject.toml --universal --python-version 3.11 --generate-hashes -o requirements.lock
uv pip compile pyproject.toml --extra dev --universal --python-version 3.11 --generate-hashes -o requirements-dev.lock
printf "hatchling>=1.27\neditables>=0.5\n" | uv pip compile - --universal --python-version 3.11 --generate-hashes -o requirements-build.lock
```

The pre-commit hooks use the tools installed in your virtual environment, so activate it before committing; that keeps their versions in line with the lock files.

CI runs the checks and tests on Python 3.11 through 3.15, verifies that the lock files match `pyproject.toml`, audits every dependency for known vulnerabilities, and builds the Docker image. Dependabot proposes updates for the GitHub Actions and the base image every week.

## Layout

```
src/linkbot/
  config.py      settings
  models.py      shared models
  storage/       SQLite, migrations and repositories
  services/      link, delivery and deletion logic
  bot/           texts, keyboards and handlers
  app.py         wires everything together
  __main__.py    entry point
```

How the layers fit together and how deletion and one-time links work is in the [architecture guide](docs/en/architecture.md). Running it on a server is covered in the [deployment guide](docs/en/deployment.md).

## Limits worth knowing

These are limits of Telegram itself that no bot can get around:

- Deleting removes the copy from the chat, but it cannot stop the recipient from saving it or taking a screenshot during those seconds. The lock blocks saving and forwarding inside the official Telegram apps, but not screenshots, and modified apps ignore it.
- If the recipient blocks the bot before the copy is due, Telegram refuses the delete and the copy stays with them.
- If the connection to Telegram drops at the moment of sending, the copy may arrive without the bot learning its message id, and then it cannot be deleted. A long `SEND_TIMEOUT` makes this rare, and it is logged when it happens.
- No message can be deleted after 48 hours, so the largest allowed `DELETE_AFTER` is 47 hours.

## License

MIT, see [LICENSE](LICENSE).
