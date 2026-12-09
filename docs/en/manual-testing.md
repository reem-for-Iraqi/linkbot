# Manual testing

English | [العربية](../ar/manual-testing.md)

The automated tests use a fake Telegram server. This checklist confirms that everything works against the real one. It takes about fifteen minutes.

You need a test bot from BotFather and two accounts: yours and a second one, or a friend.

The quoted texts below are what the bot shows, in Arabic, with a translation in parentheses.

## Setup

- [ ] Start the bot with a fresh database and check that the log says `running as @...` with no errors.
- [ ] In Telegram, type `/` and check that the five commands are listed.

## Interface

- [ ] `/start` shows the main screen with four buttons, and the `/start` message itself disappears.
- [ ] Button colours: "إنشاء رابط" (create link) and "إنشاء" (create) are green; "روابطي" (my links), "نسخ الرابط" (copy link) and "فتح المحادثة" (open chat) are blue; "تعطيل" (disable), "نعم، عطّله" (yes, disable it) and the `/forget` confirmation are red; everything else keeps the app's usual colour. Older Telegram apps show them all in the usual colour.
- [ ] "المساعدة" (help) then "رجوع" (back) edit the same message instead of sending a new one.
- [ ] "المطوّر" (developer) shows the links, and they open when tapped.
- [ ] `/start` twice: the old message is deleted and only one remains.
- [ ] Send a text without tapping "إنشاء رابط" (create link): the main screen appears and no link is created.
- [ ] Send a photo album without tapping "إنشاء رابط": all your photos stay in the chat.
- [ ] "إنشاء رابط", then "رابط دائم" (permanent link), then type `/help`, then send a text: no link is created.
- [ ] "إنشاء رابط", then "رابط دائم", then open someone else's link, then send a text: no link is created.

## Permanent link

- [ ] "إنشاء رابط", then "رابط دائم", and send a photo with a formatted caption (bold or italic), marked as a spoiler, with the caption above the photo.
- [ ] Your photo is deleted and the bot asks for a name. Tap "إنشاء" (create): the link appears, and "نسخ الرابط" (copy link) really copies it.
- [ ] Open the link from the second account: the photo arrives with the same formatting, hidden as a spoiler, caption on top, and is deleted after about five seconds.
- [ ] Forward a channel post that has a link button and a hidden link to the bot as a new link, and open it from the second account: the link button is there, the hidden link works, and custom emoji show as custom emoji (this needs the bot's owner to have Telegram Premium).
- [ ] Make a link from a video with a custom cover: the second account sees the same cover.
- [ ] Open it again: it arrives again.
- [ ] In "روابطي" (my links), tap the link, then "معاينة" (preview): the content reaches you and is deleted after a few seconds.
- [ ] Tap "تعطيل" (disable): the bot asks for confirmation. "إلغاء" (cancel) returns to the link page. Tap "تعطيل" again and "نعم، عطّله" (yes, disable it), then open the link from the second account: "هذا المحتوى غير متاح" (this content is not available).
- [ ] Send any text to the bot without tapping "إنشاء رابط": the bot says to tap "إنشاء رابط" first.

## Names and open counts

- [ ] Create a link: after the content you get "أرسل اسمًا للرابط لتمييزه (اختياري)" (send a name for the link, optional) with an "إنشاء" (create) button.
- [ ] Send a name: your message is deleted and the link appears with "الاسم:" (name). In "روابطي" its button shows the name, and the notice when someone opens it shows the name instead of the token.
- [ ] Create another link and tap "إنشاء" without a name: the link appears, and a text you send afterwards does not rename it.
- [ ] Create a link, then open a friend's link before naming it, then send a name: the name goes to your new link and its panel appears.
- [ ] Forward two messages to the bot at once while it waits for content: the link is made from the first, the second stays in the chat, and the prompt says only the first was used.
- [ ] Send a name longer than 32 characters: the bot asks for a shorter one.
- [ ] Open a permanent link twice from the second account and once from yours: its page says "مرات الفتح: 2" (opens: 2).

## Locking saving and forwarding

- [ ] "إنشاء رابط": the "قفل الحفظ والتوجيه" (lock saving and forwarding) button shows the value of `PROTECT_CONTENT`. Tap it and it flips.
- [ ] Turn the lock on, pick a link type, then tap "رجوع" (back): you are back at the type choice with the lock still on, and a text you send now does not become a link.
- [ ] With the lock on, create a link and open it from the second account: the copy cannot be forwarded or saved, and text cannot be copied.
- [ ] In "روابطي", open that link's page: it says "الحفظ والتوجيه: مقفول" (saving and forwarding: locked). Tap the lock button, then open the link again from the second account: the copy can be forwarded now.

## One-time link

- [ ] Create a one-time link for a text and check that the confirmation warns you not to open it yourself.
- [ ] In "روابطي", tap "معاينة": the content reaches you, and the link is still in the list.
- [ ] Open the link from the second account: the content arrives, and the link disappears from "روابطي".
- [ ] Open it again from any account: "هذا الرابط استُخدم مسبقًا" (this link was already used).
- [ ] Create another one-time link and open it yourself: it reaches you and is burned.

## Edge cases

- [ ] Send an album of three photos while creating: the bot says "تم حفظ الألبوم (3 عناصر)" (album saved, 3 items), and all three are deleted from the chat.
- [ ] Open it from the second account: the three photos arrive as one album, in the same order, and all are deleted after about five seconds.
- [ ] Repeat with an album of photos and videos, an album forwarded from a channel, and a live photo.
- [ ] Send an album where one photo has a caption over 1024 characters: the bot names the item, and nothing is deleted from the chat.
- [ ] Send a location or a contact while creating: "لا أستطيع تخزين هذا النوع" (I can't store this type), and the bot is still waiting for content.
- [ ] Open any link 11 times within a minute: the "please wait" message appears.
- [ ] `/disable` with a full link: "تم تعطيل الرابط" (link disabled).
- [ ] Type a command that does not exist: "لا أعرف هذا الأمر" (I don't know this command).

## Open notices

- [ ] Open a permanent link from the second account: you get "تم فتح الرابط من قِبل" (the link was opened by) with the second account's name, the content type, the first four characters of the link's token and the link's date.
- [ ] Open it again: a second notice arrives.
- [ ] "فتح المحادثة" (open chat) opens the second account's chat.
- [ ] "إغلاق" (close) deletes the notice.
- [ ] Open a one-time link from the second account: the notice also says "تم تعطيل الرابط وحذف المحتوى من البوت" (link disabled and content deleted from the bot), and has no mute button.
- [ ] Press "كتم إشعارات الرابط" (mute) under a permanent link's notice: the button disappears, and opening that link again sends no notice. Your other links still send notices.
- [ ] Open the muted link's page in "روابطي": it says "الإشعارات: مكتومة" (notices: muted). Press "تفعيل الإشعارات" (turn notices on), then open the link again: the notice is back.
- [ ] Open your own link, and preview from "روابطي": no notice.
- [ ] If you can, open a link from an account whose privacy settings hide it and that has no username: the notice arrives without "فتح المحادثة" and says the account does not allow opening a chat.

## Restart

- [ ] Open a link from the second account and stop the bot right away, before five seconds pass.
- [ ] Start it again: the copy is deleted after startup, and the log says `recovering 1 pending deletion(s)`.

## Deleting data

- [ ] `/forget`, then "إلغاء" (cancel): nothing is deleted.
- [ ] `/forget`, then "نعم، احذف كل شيء" (yes, delete everything): "روابطي" is empty, and all your old links say "غير متاح".
- [ ] `/forget`, wait more than ten minutes, then tap "نعم، احذف كل شيء": "انتهت مهلة التأكيد" (confirmation expired) appears, the confirmation is shown again, and nothing is deleted.

## Docker

- [ ] `docker compose up -d`, then after a minute `docker compose ps`: the container is `healthy`.
- [ ] Open a link from the second account, then `docker compose restart` right away: the copy is deleted once the bot is back.
