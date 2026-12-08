import inspect
import json
import time
from dataclasses import dataclass, field
from itertools import count
from types import SimpleNamespace
from typing import Any

from telegram import Bot
from telegram.request import BaseRequest, RequestData


def assert_real_call(method: str, kwargs: dict[str, Any]) -> None:
    inspect.signature(getattr(Bot, method)).bind(None, **kwargs)


TEST_TOKEN = "123456789:AAtesttokenTESTTOKENtesttokenTESTTOKEN"

BOT_USER = {"id": 999, "is_bot": True, "first_name": "Link", "username": "link_test_bot"}


class FakeTelegram(BaseRequest):
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self._failures: dict[str, list[tuple[int, str, int | None]]] = {}
        self._message_ids = count(1000)
        self.sent_ids: list[int] = []
        self._sent: list[tuple[int, int]] = []
        self._answered: set[str] = set()

    async def initialize(self) -> None:
        pass

    async def shutdown(self) -> None:
        pass

    @property
    def read_timeout(self) -> float | None:
        return None

    def fail_next(
        self, method: str, status: int, description: str, retry_after: int | None = None
    ) -> None:
        self._failures.setdefault(method, []).append((status, description, retry_after))

    def calls_to(self, method: str) -> list[dict[str, Any]]:
        return [params for name, params in self.calls if name == method]

    def sent_texts(self) -> list[str]:
        return [p["text"] for p in self.calls_to("sendMessage")]

    def texts_to(self, chat_id: int) -> list[str]:
        return [p["text"] for p in self.calls_to("sendMessage") if int(p["chat_id"]) == chat_id]

    def ids_sent_to(self, chat_id: int) -> list[int]:
        return [message_id for chat, message_id in self._sent if chat == chat_id]

    def edited_texts(self) -> list[str]:
        return [p["text"] for p in self.calls_to("editMessageText")]

    def panel_texts(self) -> list[str]:
        return [
            p["text"]
            for name, p in self.calls
            if name in {"sendMessage", "editMessageText"} and "reply_markup" in p
        ]

    def deleted_ids(self) -> set[int]:
        return {int(p["message_id"]) for p in self.calls_to("deleteMessage")}

    def clear(self) -> None:
        self.calls.clear()
        self.sent_ids.clear()
        self._sent.clear()

    async def do_request(
        self,
        url: str,
        method: str,
        request_data: RequestData | None = None,
        read_timeout: Any = None,
        write_timeout: Any = None,
        connect_timeout: Any = None,
        pool_timeout: Any = None,
    ) -> tuple[int, bytes]:
        name = url.rsplit("/", 1)[-1]
        params = request_data.parameters if request_data else {}
        self.calls.append((name, params))

        if name == "answerCallbackQuery":
            query_id = str(params["callback_query_id"])
            if query_id in self._answered:
                return _refusal(400, "Bad Request: query is too old and response timeout expired")
            self._answered.add(query_id)

        pending = self._failures.get(name)
        if pending:
            return _refusal(*pending.pop(0))

        return 200, json.dumps({"ok": True, "result": self._result(name, params)}).encode()

    def _result(self, name: str, params: dict[str, Any]) -> Any:
        if name == "getMe":
            return BOT_USER
        if name == "sendMediaGroup":
            return [self._result("sendPhoto", params) for _ in params["media"]]
        if name.startswith("send"):
            message = _message(next(self._message_ids), int(params["chat_id"]), BOT_USER)
            self.sent_ids.append(message["message_id"])
            self._sent.append((int(params["chat_id"]), message["message_id"]))
            if "text" in params:
                message["text"] = params["text"]
            return message
        if name == "editMessageText":
            message = _message(int(params["message_id"]), int(params["chat_id"]), BOT_USER)
            message["text"] = params["text"]
            return message
        return True


def _refusal(status: int, description: str, retry_after: int | None = None) -> tuple[int, bytes]:
    body: dict[str, Any] = {"ok": False, "error_code": status, "description": description}
    if retry_after is not None:
        body["parameters"] = {"retry_after": retry_after}
    return status, json.dumps(body).encode()


def _user(user_id: int, **fields: Any) -> dict[str, Any]:
    return {"id": user_id, "is_bot": False, "first_name": f"user{user_id}", **fields}


def _message(message_id: int, chat_id: int, sender: dict[str, Any]) -> dict[str, Any]:
    return {
        "message_id": message_id,
        "date": int(time.time()),
        "chat": {"id": chat_id, "type": "private"},
        "from": sender,
    }


class Updates:
    def __init__(self) -> None:
        self._update_ids = count(1)
        self._message_ids = count(1)

    def message(self, user_id: int, **fields: Any) -> dict[str, Any]:
        message = _message(next(self._message_ids), user_id, _user(user_id))
        message.update(fields)
        return {"update_id": next(self._update_ids), "message": message}

    def command(self, user_id: int, text: str, **sender: Any) -> dict[str, Any]:
        command = text.split()[0]
        entity = {"type": "bot_command", "offset": 0, "length": len(command)}
        update = self.message(user_id, text=text, entities=[entity])
        update["message"]["from"] = _user(user_id, **sender)
        return update

    def text(self, user_id: int, text: str) -> dict[str, Any]:
        return self.message(user_id, text=text)

    def photo(self, user_id: int, file_id: str = "photo-1", **fields: Any) -> dict[str, Any]:
        size = {"file_id": file_id, "file_unique_id": f"u-{file_id}", "width": 640, "height": 480}
        return self.message(user_id, photo=[size], **fields)

    def callback(
        self,
        user_id: int,
        data: str,
        panel_id: int = 500,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        message = _message(panel_id, user_id, BOT_USER) | {"text": "panel"}
        if reply_markup is not None:
            message["reply_markup"] = reply_markup
        return {
            "update_id": next(self._update_ids),
            "callback_query": {
                "id": f"q{next(self._message_ids)}",
                "from": _user(user_id),
                "chat_instance": "instance",
                "data": data,
                "message": message,
            },
        }


@dataclass
class FakeJob:
    callback: Any
    when: float
    data: Any
    name: str | None
    removed: bool = False

    def schedule_removal(self) -> None:
        self.removed = True


@dataclass
class FakeJobQueue:
    jobs: list[FakeJob] = field(default_factory=list)
    repeating: dict[str, FakeJob] = field(default_factory=dict)

    def run_once(
        self,
        callback: Any,
        when: float,
        data: Any = None,
        name: str | None = None,
        job_kwargs: dict[str, Any] | None = None,
    ):
        assert (job_kwargs or {}).get("misfire_grace_time", 1) is None
        job = FakeJob(callback, when, data, name)
        self.jobs.append(job)
        return job

    def run_repeating(
        self,
        callback: Any,
        interval: float,
        first: float | None = None,
        name: str | None = None,
        job_kwargs: dict[str, Any] | None = None,
    ):
        assert (job_kwargs or {}).get("misfire_grace_time", 1) is None
        job = FakeJob(callback, first or 0, None, name)
        self.repeating[name or ""] = job
        return job

    @property
    def active(self) -> list[FakeJob]:
        return [job for job in self.jobs if not job.removed]

    async def fire(self, job: FakeJob, bot: Any) -> None:
        job.removed = True
        await job.callback(SimpleNamespace(bot=bot, job=job))

    async def fire_repeating(self, name: str, bot: Any) -> None:
        job = self.repeating[name]
        await job.callback(SimpleNamespace(bot=bot, job=job))
