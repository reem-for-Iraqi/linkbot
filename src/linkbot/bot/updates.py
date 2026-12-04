from telegram import CallbackQuery, Message, Update, User


class IncompleteUpdate(Exception):
    pass


def message_from(update: Update) -> tuple[Message, User]:
    message, user = update.effective_message, update.effective_user
    if message is None or user is None:
        raise IncompleteUpdate(f"update {update.update_id} has no message or sender")
    return message, user


def query_from(update: Update) -> tuple[CallbackQuery, User]:
    query, user = update.callback_query, update.effective_user
    if query is None or user is None:
        raise IncompleteUpdate(f"update {update.update_id} has no callback query or sender")
    return query, user
