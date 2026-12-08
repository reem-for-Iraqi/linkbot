# Architecture

English | [العربية](../ar/architecture.md)

The project has three layers, each depending on the ones below it:

```
bot  →  services  →  storage
  ↘        ↓          ↙
     config, models
```

`config` and `models` are a shared base that imports nothing from the rest of the project. `storage` does not know about settings at all; every value it needs is passed in when it is created.

Two deliberate exceptions:

- `app.py` is where every object is built and wired, so it imports from every layer.
- The `bot` layer uses `SessionRepository` directly, for the reason given in the bot section.

## models

Shared data types: `Content`, `Link`, `LinkSummary` and `PendingDeletion`, the content and link kinds (`ContentType` and `LinkMode`), and the exceptions. Content and link kinds are always enum values, never free text, so an unknown value in the database is rejected when it is read instead of spreading through the code.

## storage

Everything that touches SQLite.

- `database.py` manages a single connection behind a lock, and runs queries in a worker thread through `asyncio.to_thread` so the event loop never blocks.
- `migrations.py` upgrades the database one step at a time. Each version from 5 to 11 has a function that brings the database up from the previous version. Only the steps not yet applied run, and the version is recorded after each one. A new database goes through the same steps, so there is no second schema that could drift from it. The tests build a database for every historical version, upgrade it, and compare its schema to a fresh one column by column and index by index.
- `links.py`, `pending.py` and `sessions.py` are one repository per table.

## services

The logic itself, kept apart from interface details.

- `links.py` creates and disables links, enforces quotas, pages through links and claims one-time links.
- `content.py` extracts content from a Telegram message and sends it again.
- `delivery.py` delivers a link to whoever opens it, with a per-user rate limit.
- `deletion.py` schedules deletion of copies and retries.
- `throttle.py` a simple sliding window that counts requests.
- `retry.py` reads the wait time Telegram asks for.
- `tokens.py` generates and validates tokens.

## bot

The interface: texts in `texts.py`, keyboards in `keyboards.py`, the `callback_data` format in `callbacks.py`, and handlers in `handlers/`.

`panel.py` keeps a single control message per user. It sends the new one first and only then deletes the old one, so the user is never left without a message if sending fails. Each user has their own lock, so concurrent commands from the same user cannot leave orphaned messages behind.

User sessions (whether the bot is waiting for content, and where the control message is) are interface state, so this layer uses `SessionRepository` directly rather than going through a service layer that would add nothing. Waiting for content ends after `AWAITING_TIMEOUT`, or on any command, including opening a link with `/start`, and when going back to the main menu. Content sent after it ends gets a reply saying why nothing was created: either "create a link first" or "the wait expired".

`albums.py` gathers albums. Telegram sends each item of an album as its own update, all sharing a `media_group_id`, and the bot handles updates concurrently. Updates are handled concurrently, so `SessionRepository.begin_create` takes a lock that admits messages one at a time, in the order Telegram delivered them. That keeps "the first message" and "the first album" true when several arrive together. The first item of an album opens a basket and waits until `ALBUM_WAIT` seconds pass with no new item, ten seconds at most. While it waits, items of any other album are left out instead of taking its place. The other items join the basket as they arrive. The items are then put back in the order they were sent, by message id, and saved as one link.

- **Storage.** An album is stored as content of type `album`, with each item's file, caption, formatting and spoiler setting in `meta`. The wipe statement clears `meta` along with everything else, so an album is wiped the same way as any other content.
- **Sending.** It goes out with `sendMediaGroup`, and each message of the group gets its own deletion row. Telegram sends a group whole or not at all, so one-time links keep their rules. Albums cannot carry buttons, so link buttons are not kept for them.
- **Refusals.** A caption over Telegram's limit refuses the whole album, names the item, and deletes nothing from the chat.
- **Late items.** An item that arrives after the basket closed is left out. It is deleted from the chat if the link was made, and kept if it was not.

`updates.py` pulls the message and user out of an update with guaranteed types. The filters ensure both are present; if they are somehow missing, the exception goes to the global error handler.

The global error handler answers the button press if it can, then shows the error in the control message. Telegram accepts only one answer per button press, and the handlers usually answer before they start working, so the control message is what guarantees the user sees the error.

The `/forget` confirmation button carries the time it was created and is rejected after ten minutes. Pressing an old button shows the confirmation again.

`app.py` builds the objects, wires them, and stores them in `bot_data` so handlers can reach them through `get_deps`. `Deps` also carries the `Database`, but only `app.py` uses it, to close the database and truncate the WAL file during cleanup.

## Life of a delivered copy

1. A user opens the link; the bot sends the copy and stores `(chat_id, message_id)` in `pending_deletions` with its delete time.
2. A `JobQueue` job deletes the message when the time comes. The scheduler skips, by default, any job that runs more than a second late, for example when the server is busy or the bot is just starting. That is why every job in the bot is scheduled with `misfire_grace_time=None`: a late job runs as soon as it can instead of being skipped.
3. If deleting fails because of the network or Telegram's limits, it is retried with a doubling delay, up to `DELETE_MAX_RETRIES` times.
4. After that the sweeper takes over: a periodic job that reads overdue rows from the database and tries again.
5. A row is finally given up after `PENDING_MAX_ATTEMPTS` attempts or after 48 hours, the point past which Telegram no longer allows deleting.

Deletion jobs are not named after the chat, so the scheduler's logs never reveal who opened links.

When the bot restarts, pending rows are read back and scheduled at their original time, keeping the attempt count. Overdue rows are spread over short intervals instead of all firing at once. Only the first `RECOVERY_LIMIT` rows are scheduled directly; the sweeper picks up the rest on its next runs.

There is one small window this does not cover: between the copy arriving and its message id being stored. If the bot stops in that fraction of a second, the copy has no deletion scheduled.

If a link is disabled while a copy is being sent, the bot checks again after sending and deletes the copy right away.

When someone opens a link, the bot checks the time Telegram put on their `/start` message. If it is more than two minutes old, plus `CLOCK_SKEW_GRACE` in case the server clock is off, the bot was down when they tapped, so nothing is sent and they are asked to open the link again. This keeps a one-time link from being used up by a copy delivered hours later and deleted before anyone looks.

If the recipient's privacy settings refuse voice and video messages from the bot, Telegram rejects the send with `VOICE_MESSAGES_FORBIDDEN`. Nothing arrived, so a one-time link stays valid and the recipient is told which setting to change.

## One-time links

The rule: the link is disabled before anything is sent.

1. The per-user rate limit is checked first, so a link is never burned for a request that would have been refused.
2. The link is claimed with a single statement: `UPDATE links SET is_active = 0, disabled_at = ?, consumed_at = ? WHERE token = ? AND mode = 'once' AND is_active = 1`. If several people click at the same moment, it succeeds for exactly one of them. Anyone who clicks while the delivery is running is asked to try again shortly; anyone who clicks after it finishes is told the link was used.
3. The content is sent to whoever claimed the link.
4. If it is certain that nothing arrived, the link becomes valid again. That is certain in three cases: flood control (`RetryAfter`), the recipient having blocked the bot, or the connection to Telegram failing before the request left (`ConnectError`, `ConnectTimeout` and `PoolTimeout`). The release is a single statement conditioned on the claim time itself and on the content still being there: `UPDATE links SET is_active = 1 ... WHERE consumed_at = ? AND disabled_at = ? AND file_id IS NOT NULL ...`. If the owner disables the link during the delivery, `disabled_at` changes, the release fails and the link stays disabled.
5. In every other case the content is wiped from the database (`file_id`, text, formatting and extra data): the delivery succeeded, Telegram rejected the content itself, or the connection dropped after the request left so we cannot know whether the message arrived. When in doubt, the link is burned.
6. A small record without any content remains: the token, the owner, the content type, the link type, and when it was created and used. That record is what lets the bot answer "already used" instead of "not available". It is deleted after `DISABLED_RETENTION_DAYS`.

`LinkService` keeps in memory the links whose delivery is running right now, and who claimed each one, so periodic cleanup never wipes the content of a link that is still being sent, however long that takes. Someone else who clicks during that time is asked to try again shortly. The person who claimed it, tapping twice, gets no reply, since their copy is already on its way. If the bot stops between the claim and the wipe, it wipes all content left in disabled links on the next start, since no delivery can be running at that moment.

A click by the owner burns the link like anyone else's. The "معاينة" (preview) button in "روابطي" (my links) does not.

When the owner disables any link, permanent or one-time, its content is wiped in the same statement that disables it. Someone who opens a one-time link that its owner disabled before it was used sees "not available", not "already used".

## Link names and open counts

After the content is accepted, the link already exists and the bot asks for an optional name. The session remembers which link is waiting for one (`naming_token`) and when the prompt went out (`naming_at`). The next text sent after the prompt becomes the name, and "إنشاء" (create) skips it.

- **The step survives other actions.** Opening a friend's link or going through the menus does not end it, so a name typed afterwards still lands on the right link and brings its panel back. It ends with a name, with "إنشاء", when a new link is started, or after `AWAITING_TIMEOUT`.
- **Messages sent together are not names.** The bot keeps one message per link. Anything sent before the prompt appeared, judged by Telegram's own timestamp on the message, is left in the chat and the prompt says that only the first message was used. While the first message is still being saved (`creating_at`), anything else is counted the same way and reported when the prompt goes out.

- Whitespace is collapsed and the name is limited to 32 characters.
- It is escaped in the panels that use HTML and sent as plain text, isolated with FSI/PDI, in notices.
- A name can say who the content is for, so it is wiped in the same statement as the content: when a link is disabled, used up, or forgotten.

Disabling a link from the created panel or from its page asks for confirmation first, since it cannot be undone. `/disable` does not ask: typing the command is the confirmation.

`opens` counts copies delivered to people other than the owner. The owner's own opens and previews are not counted. Counting happens after delivery, and if it fails the error is logged and the delivery is unaffected. One-time links do not show a count.

## Locking saving and forwarding

Telegram takes `protect_content` with every message a bot sends, so the lock is stored per link in the `protected` column and passed to each send, previews included. The creation screen has a switch that starts at `PROTECT_CONTENT`; its state travels in the buttons' callback data, so flipping it stores nothing. Picking a link type saves the choice in the session with the type, and the link is created with it. The link page in "روابطي" flips it later, and the change applies to the next copy sent; copies already delivered keep what they were sent with.

Links and sessions from before the column existed hold `NULL`, and the repositories read that as `PROTECT_CONTENT`, so upgrading does not unlock links that were protected by the global setting.

## Open notices

`bot/notices.py` tells the owner each time one of their links is opened. `DeliveryService.open_link` takes an `on_opened` callback and calls it only when a copy was delivered, or when a one-time link was used up by a send that may or may not have arrived. Refused, throttled or failed opens send nothing. The service decides when; the bot layer decides what the notice looks like, which keeps Telegram wording out of the services.

The callback does not send anything itself. It queues a job, so the person who opened the link gets their reply and their `/start` deleted without waiting for the owner's notice, and a bug in the notice ends up in the log instead of showing them an error.

- The notice says "تم فتح الرابط من قِبل" (the link was opened by) followed by the opener's name, then the content type, the first four characters of the link's token and when the link was created. The token prefix tells apart two links of the same type made in the same minute; the full token is never shown. For a one-time link it adds that the link is disabled and its content deleted from the bot; by the time the callback runs, the content has already been wiped. If that wipe fails, the link is still counted as used and housekeeping wipes the content on its next run.
- If a one-time link was used up by a send that failed halfway, the owner is told it may not have arrived, so they can make a new link.
- Telegram does not tell bots whether a message was read, so the notice reports that the link was opened, not that the content was seen.
- The name is sent as plain text with no parse mode, so a name containing markup cannot change how the notice looks.
- Opening your own link and previewing from "روابطي" are not announced.
- The "فتح المحادثة" (open chat) button links to `tg://user?id=<id>`. Telegram refuses that button for accounts whose privacy settings forbid it. The bot then tries `https://t.me/<username>` if the account has one, and otherwise sends the notice without the button and says the account does not allow opening a chat.
- "إغلاق" (close) deletes the notice. Telegram does not let bots delete messages older than 48 hours, so for an older notice the button removes the notice's buttons instead.
- If the owner has blocked the bot, the notice is dropped and the delivery is unaffected.

A permanent link posted somewhere busy can be opened hundreds of times a minute, while Telegram lets a bot send about one message a second to the same chat. Two things keep that in check:

- **A cap per owner.** At most `NOTICE_LIMIT` notices per owner in `NOTICE_WINDOW` seconds, 20 a minute by default, across all of their links. Opens beyond that are counted, and one message at the end of the window says how many there were. The count lives in memory, so a restart in the middle of a window loses it.
- **Muting.** The notice for a permanent link has a "كتم إشعارات الرابط" (mute) button, and the link's page in "روابطي" has a switch that turns notices for that link off and on again. The setting is stored with the link. One-time links have no mute button, since they can only be opened once.

The opener's name is not stored: it goes straight into the notice and is not written to the database. Their chat id is: like every recipient, it sits in `pending_deletions` until their copy is deleted, and it appears in the log. People who open a link are not told that the owner is notified. `NOTIFY_OPENS=false` turns notices off for the whole bot.

## Wiping the file itself

Deleting a row in SQLite does not erase its data from the file; it only marks the space as free. So the bot runs with `secure_delete`, which overwrites everything it wipes with zeros. Old page copies in the WAL file are merged into the database and the file is truncated (`wal_checkpoint(TRUNCATE)`) after every wipe: disabling a link, using up a one-time link, `/forget`, and upgrading the database at startup. The tests read the database files after each of these and check that the text is gone; the `/forget` test goes through the real handler with no extra step from the test itself.

Backups you took before a wipe are outside the bot's control.

## Deleting a user's data

`/forget` asks for confirmation, then deletes all of the user's rows from the links table and their session, then truncates the WAL file. It does not touch `pending_deletions`, because those rows belong to copies sent to other people that still need deleting.

One thing remains: the `creations` table records the user id and the time of every link they created, with no content, to enforce `MAX_LINKS_PER_DAY`. If `/forget` deleted it, the limit could be bypassed by creating and forgetting over and over. Rows in this table are deleted automatically after 24 hours.

## Memory and resources

Everything the bot keeps in memory is bounded and cleaned up:

| Object | What it holds | When it is cleaned |
|---|---|---|
| `Throttle` | Times of recent requests per user, at most `DELIVERY_LIMIT` each | Old times on every request, idle users on every cleanup run |
| `Notices` | Times of recent notices per owner, at most `NOTICE_LIMIT` each, and a count of the opens held back | Times like `Throttle`; the count when its summary is sent |
| `Albums` | Albums being gathered, and the outcome of each album | A basket as soon as gathering ends; outcomes and closed-album markers after two minutes, on the next album |
| `Panel` | A lock per user | Each lock disappears by itself once nobody is using it (`WeakValueDictionary`) |
| `DeletionService` | The current deletion job for each copy | When the job runs or is replaced |
| `LinkService` | Links whose delivery is running | When the delivery ends, in `finally` |

Other resources:

- **Database:** one connection, opened at startup and closed at shutdown, and closed immediately if the upgrade fails.
- **Threads:** database queries go through asyncio's default thread pool, and the lock ensures only one query runs at a time.
- **HTTP connections:** managed by python-telegram-bot itself.
- **Caching:** the bot does not need a cache. Settings are fixed after startup, the library keeps the bot's username after the first connection, and everything else is read from the database because it can change at any moment.

On shutdown, python-telegram-bot waits for every running update to finish, including a delivery waiting out flood control. That is why the stop timeout in Docker and systemd is three minutes.

## Operating limits

These are deliberate limits that suit the size of the bot, not defects:

- **Single instance.** Telegram allows only one polling session per token, the database is a local SQLite file, and in-flight deliveries are tracked in this instance's memory. There is no way to spread it across several servers.
- **One database connection.** Every query goes through one lock. That is enough for thousands of users, since each query takes a fraction of a millisecond.
- **Rate limit in memory.** It resets on restart. That is fine, because its purpose is to stop bursts, not to keep an exact long-term count.
- **Telegram's own limits:** about 30 messages per second for the whole bot, and no deleting messages after 48 hours.
- **An album item can miss the album.** The bot waits `ALBUM_WAIT` seconds of quiet for the rest of an album. An item that Telegram delivers later than that, on a very slow connection, is left out of the link.

## Tests

`tests/test_bot.py` builds the real application with `build_application` and replaces only the HTTP layer with a fake server (`tests/fakes.py`). Every update goes through the same filters, handlers, services and database as in production, and any ERROR log during a test fails it. The fake server refuses a second answer to the same button press, as Telegram does. The other test files cover each layer on its own.

The fake bots in the layer tests check every call against the real method signatures in python-telegram-bot, so no test can pass while calling a parameter the library does not have. The fake job queue rejects any job that is not scheduled with `misfire_grace_time=None`.

The fake job queue does not reproduce real scheduling timing, so two tests run the real `JobQueue`. One freezes the event loop for two and a half seconds right after scheduling a deletion due in one second, so the due time passes while the bot is frozen. The other delays startup after recovering overdue jobs. Both check that the copy was deleted.
