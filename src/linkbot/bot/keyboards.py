from telegram import CopyTextButton, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import KeyboardButtonStyle as Style

from linkbot.bot import callbacks, texts
from linkbot.models import LinkMode
from linkbot.services.links import LinksPage


def _button(label: str, data: str, style: Style | None = None) -> InlineKeyboardButton:
    return InlineKeyboardButton(label, callback_data=data, style=style)


BACK_BUTTON = _button(texts.BUTTON_BACK, callbacks.HOME)
BACK = InlineKeyboardMarkup([[BACK_BUTTON]])

HOME = InlineKeyboardMarkup(
    [
        [
            _button(texts.BUTTON_CREATE, callbacks.CREATE, Style.SUCCESS),
            _button(texts.BUTTON_MY_LINKS, callbacks.links_list(0), Style.PRIMARY),
        ],
        [
            _button(texts.BUTTON_HELP, callbacks.HELP),
            _button(texts.BUTTON_DEVELOPER, callbacks.DEVELOPER),
        ],
    ]
)


def choose_mode(protected: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                _button(
                    texts.BUTTON_PERMANENT, callbacks.create_with(LinkMode.PERMANENT, protected)
                ),
                _button(texts.BUTTON_ONCE, callbacks.create_with(LinkMode.ONCE, protected)),
            ],
            [_button(texts.lock_button(protected), callbacks.create_lock(not protected))],
            [BACK_BUTTON],
        ]
    )


def confirm_disable(token: str) -> InlineKeyboardMarkup:
    return _confirm(callbacks.disable(token), callbacks.finish(token))


def confirm_remove(ref: callbacks.LinkRef) -> InlineKeyboardMarkup:
    return _confirm(
        callbacks.remove(ref.offset, ref.token), callbacks.view(ref.offset, ref.position, ref.token)
    )


def _confirm(yes: str, no: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                _button(texts.BUTTON_CONFIRM_DISABLE, yes, Style.DANGER),
                _button(texts.BUTTON_CANCEL, no),
            ]
        ]
    )


def finish(token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [[_button(texts.BUTTON_FINISH, callbacks.finish(token), Style.SUCCESS)]]
    )


def back_to_mode(protected: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[_button(texts.BUTTON_BACK, callbacks.create_lock(protected))]])


def confirm_forget(issued_at: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [_button(texts.BUTTON_FORGET, callbacks.forget(issued_at), Style.DANGER)],
            [_button(texts.BUTTON_CANCEL, callbacks.HOME)],
        ]
    )


CLOSE = InlineKeyboardMarkup([[_button(texts.BUTTON_CLOSE, callbacks.CLOSE)]])


def open_notice(chat_url: str | None, mute_token: str | None) -> InlineKeyboardMarkup:
    rows = []
    if chat_url:
        rows.append(
            [InlineKeyboardButton(texts.BUTTON_OPEN_CHAT, url=chat_url, style=Style.PRIMARY)]
        )
    if mute_token:
        rows.append([_button(texts.BUTTON_MUTE, callbacks.mute(mute_token))])
    return InlineKeyboardMarkup([*rows, *CLOSE.inline_keyboard])


def without(markup: InlineKeyboardMarkup, data: str) -> InlineKeyboardMarkup:
    rows = (
        [button for button in row if button.callback_data != data] for row in markup.inline_keyboard
    )
    return InlineKeyboardMarkup([row for row in rows if row])


def copy_button(url: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        texts.BUTTON_COPY, copy_text=CopyTextButton(url), style=Style.PRIMARY
    )


def developer(contact_url: str | None) -> InlineKeyboardMarkup:
    contact = [(texts.BUTTON_CONTACT, contact_url)] if contact_url else []
    links = [*contact, *texts.DEVELOPER_LINKS]
    rows = [[InlineKeyboardButton(label, url=url)] for label, url in links]
    return InlineKeyboardMarkup([*rows, [BACK_BUTTON]])


def created_link(url: str, token: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                copy_button(url),
                _button(texts.BUTTON_DISABLE_LINK, callbacks.confirm_disable(token), Style.DANGER),
            ],
            [BACK_BUTTON],
        ]
    )


def links_page(page: LinksPage) -> InlineKeyboardMarkup:
    rows = [
        [
            _button(
                texts.list_button(page.offset + position + 1, item),
                callbacks.view(page.offset, position, item.token),
            )
        ]
        for position, item in enumerate(page.items)
    ]

    nav = []
    if page.has_previous:
        previous = max(0, page.offset - page.page_size)
        nav.append(_button(texts.BUTTON_PREVIOUS, callbacks.links_list(previous)))
    if page.has_next:
        nav.append(_button(texts.BUTTON_NEXT, callbacks.links_list(page.offset + page.page_size)))
    if nav:
        rows.append(nav)

    rows.append([BACK_BUTTON])
    return InlineKeyboardMarkup(rows)


def link_detail(
    ref: callbacks.LinkRef, url: str, protected: bool, notified: bool | None
) -> InlineKeyboardMarkup:
    rows = [
        [
            _button(texts.BUTTON_PREVIEW, callbacks.preview(ref.offset, ref.position, ref.token)),
            _button(
                texts.BUTTON_DISABLE,
                callbacks.confirm_remove(ref.offset, ref.position, ref.token),
                Style.DANGER,
            ),
        ],
        [copy_button(url)],
        [
            _button(
                texts.lock_button(protected),
                callbacks.toggle_protect(ref.offset, ref.position, ref.token),
            )
        ],
    ]
    if notified is not None:
        label = texts.BUTTON_MUTE if notified else texts.BUTTON_UNMUTE
        toggle = callbacks.toggle_notices(ref.offset, ref.position, ref.token)
        rows.append([_button(label, toggle)])
    rows.append([_button(texts.BUTTON_BACK, callbacks.links_list(ref.offset))])
    return InlineKeyboardMarkup(rows)
