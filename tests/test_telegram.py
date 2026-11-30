from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import httpx
import pytest

import kimi_bridge.platforms.telegram as telegram_module
from kimi_bridge.interactions import (
    ApprovalDecision,
    ApprovalPrompt,
    ApprovalRequest,
    ApprovalResponse,
    InteractionOutcome,
    MultipleChoiceAnswer,
    MultipleChoiceWithOtherAnswer,
    OtherAnswer,
    Question,
    QuestionOption,
    QuestionPrompt,
    QuestionRequest,
    QuestionResponse,
    SingleChoiceAnswer,
    SkippedAnswer,
)
from kimi_bridge.platforms.base import (
    ActorRef,
    ConversationRef,
    InboundInteraction,
    InboundMessage,
    OutboundFile,
)
from kimi_bridge.platforms.telegram import (
    TELEGRAM_FILE_LIMIT,
    TELEGRAM_TEXT_LIMIT,
    TelegramAdapter,
    TelegramAPIError,
    TelegramBotAPI,
    TelegramFileTooLarge,
)


class FakeTelegramAPI:
    def __init__(
        self, update_batches: list[list[dict[str, Any]]] | None = None
    ) -> None:
        self.requests: list[tuple[str, dict[str, Any], float | None]] = []
        self.events: list[str] = []
        self.files: dict[str, bytes] = {}
        self.file_requests: list[tuple[str, int | None]] = []
        self.sent_message_ids: list[int] = []
        self.uploads: list[
            tuple[str, dict[str, tuple[str, bytes, str]]]
        ] = []
        self.closed = False
        self.edit_error: TelegramAPIError | None = None
        self.poll_waiting = asyncio.Event()
        self._poll_block = asyncio.Event()
        self._update_batches = list(update_batches or [])
        self._next_message_id = 100

    async def request(
        self,
        method: str,
        payload: dict[str, Any] | None = None,
        *,
        files: dict[str, tuple[str, bytes, str]] | None = None,
        timeout: float | None = None,
    ) -> Any:
        request_payload = dict(payload or {})
        self.requests.append((method, request_payload, timeout))
        self.events.append(f"api:{method}")
        if files is not None:
            self.uploads.append((method, files))
        if method == "getMe":
            return {"id": 999, "is_bot": True, "first_name": "Bridge"}
        if method == "deleteWebhook":
            return True
        if method == "getUpdates":
            if self._update_batches:
                return self._update_batches.pop(0)
            self.poll_waiting.set()
            await self._poll_block.wait()
            return []
        if method == "sendMessage":
            message_id = self._next_message_id
            self._next_message_id += 1
            self.sent_message_ids.append(message_id)
            return {
                "message_id": message_id,
                "chat": {"id": request_payload["chat_id"], "type": "private"},
            }
        if method in {"sendPhoto", "sendDocument"}:
            message_id = self._next_message_id
            self._next_message_id += 1
            return {
                "message_id": message_id,
                "chat": {"id": request_payload["chat_id"], "type": "private"},
            }
        if method == "editMessageText":
            if self.edit_error is not None:
                raise self.edit_error
            return {
                "message_id": request_payload["message_id"],
                "chat": {"id": request_payload["chat_id"], "type": "private"},
            }
        if method == "answerCallbackQuery":
            return True
        raise AssertionError(f"unexpected Telegram method: {method}")

    async def get_file(self, file_id: str, *, known_size: int | None = None) -> bytes:
        self.file_requests.append((file_id, known_size))
        if known_size is not None and known_size > TELEGRAM_FILE_LIMIT:
            raise TelegramFileTooLarge("too large")
        return self.files[file_id]

    async def close(self) -> None:
        self.closed = True
        self._poll_block.set()


async def _wait_for(predicate: Any, timeout: float = 1.0) -> None:
    async def wait() -> None:
        while not predicate():
            await asyncio.sleep(0)

    await asyncio.wait_for(wait(), timeout)


def _message_update(
    update_id: int,
    *,
    message_id: int | None = None,
    user_id: int = 111,
    chat_id: int | None = None,
    chat_type: str = "private",
    is_bot: bool = False,
    text: str | None = "hello",
    reply_to_message_id: int | None = None,
    **fields: Any,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "message_id": message_id if message_id is not None else update_id,
        "date": 1_700_000_000 + update_id,
        "chat": {
            "id": chat_id if chat_id is not None else user_id,
            "type": chat_type,
        },
        "from": {
            "id": user_id,
            "is_bot": is_bot,
            "first_name": "Allowed",
        },
        **fields,
    }
    if text is not None:
        message["text"] = text
    if reply_to_message_id is not None:
        message["reply_to_message"] = {"message_id": reply_to_message_id}
    return {"update_id": update_id, "message": message}


def _callback_update(
    update_id: int,
    *,
    data: str,
    message_id: int,
    user_id: int = 111,
    chat_id: int | None = None,
) -> dict[str, Any]:
    return {
        "update_id": update_id,
        "callback_query": {
            "id": f"query-{update_id}",
            "from": {
                "id": user_id,
                "is_bot": False,
                "first_name": "Allowed",
            },
            "message": {
                "message_id": message_id,
                "date": 1_700_000_000,
                "chat": {
                    "id": chat_id if chat_id is not None else user_id,
                    "type": "private",
                },
            },
            "data": data,
        },
    }


async def _start_adapter(
    api: FakeTelegramAPI,
    *,
    on_message: Any | None = None,
    on_interaction: Any | None = None,
) -> TelegramAdapter:
    async def discard_message(_adapter: Any, _message: InboundMessage) -> None:
        pass

    async def discard_interaction(
        _adapter: Any, _interaction: InboundInteraction
    ) -> None:
        pass

    adapter = TelegramAdapter(
        "123456:secret-token",
        {111},
        api=api,
        poll_timeout=1,
    )
    await adapter.start(
        on_message or discard_message,
        on_interaction or discard_interaction,
    )
    await asyncio.wait_for(api.poll_waiting.wait(), 1)
    return adapter


def _requests(api: FakeTelegramAPI, method: str) -> list[dict[str, Any]]:
    return [payload for name, payload, _timeout in api.requests if name == method]


def _latest_markup(api: FakeTelegramAPI) -> dict[str, Any]:
    for method, payload, _timeout in reversed(api.requests):
        if method in {"sendMessage", "editMessageText"}:
            markup = payload.get("reply_markup")
            if (
                isinstance(markup, dict)
                and isinstance(markup.get("inline_keyboard"), list)
                and markup["inline_keyboard"]
            ):
                return markup
    raise AssertionError("no inline keyboard request")


def _button_data(markup: dict[str, Any], label: str) -> str:
    for row in markup["inline_keyboard"]:
        for button in row:
            if button["text"].removeprefix("✓ ") == label:
                return button["callback_data"]
    raise AssertionError(f"button not found: {label}")


def _approval_prompt() -> ApprovalPrompt:
    return ApprovalPrompt(
        interaction_id="interaction-approval",
        request=ApprovalRequest(
            id="approval-1",
            session_id="session-1",
            tool_name="Shell",
            action="Run command",
            input_display={"command": "touch approved.txt"},
        ),
        session_title="Approval test",
        workspace="/tmp/project",
    )


def _question_prompt() -> QuestionPrompt:
    return QuestionPrompt(
        interaction_id="interaction-question",
        request=QuestionRequest(
            id="question-1",
            session_id="session-1",
            questions=(
                Question(
                    id="single",
                    text="Pick one",
                    options=(
                        QuestionOption("a", "A"),
                        QuestionOption("b", "B"),
                    ),
                ),
                Question(
                    id="multi",
                    text="Pick many",
                    options=(
                        QuestionOption("x", "X"),
                        QuestionOption("y", "Y"),
                    ),
                    multi_select=True,
                ),
                Question(
                    id="other",
                    text="Custom",
                    options=(QuestionOption("fixed", "Fixed"),),
                    allow_other=True,
                    other_label="Custom answer",
                ),
                Question(
                    id="multi-other",
                    text="Many plus custom",
                    options=(
                        QuestionOption("left", "Left"),
                        QuestionOption("right", "Right"),
                    ),
                    multi_select=True,
                    allow_other=True,
                ),
                Question(
                    id="skip",
                    text="Skip this",
                    options=(QuestionOption("only", "Only"),),
                ),
            ),
        ),
        session_title="Question test",
        workspace="/tmp/project",
    )


async def test_bot_api_retries_429_and_never_logs_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "123456:very-secret-token"
    attempts = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "Too Many Requests",
                    "parameters": {"retry_after": 2},
                },
            )
        assert json.loads(request.content) == {"drop_pending_updates": True}
        return httpx.Response(200, json={"ok": True, "result": True})

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI(
        secret,
        http_client=http,
        sleep=fake_sleep,
        max_retries=1,
    )
    caplog.set_level(logging.INFO)
    try:
        assert (
            await api.request("deleteWebhook", {"drop_pending_updates": True}) is True
        )
    finally:
        await api.close()
        await http.aclose()

    assert attempts == 2
    assert delays == [2.0]
    assert secret not in caplog.text


async def test_bot_api_retries_multipart_upload_without_logging_token(
    caplog: pytest.LogCaptureFixture,
) -> None:
    secret = "123456:multipart-secret"
    attempts = 0
    bodies: list[bytes] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        bodies.append(request.content)
        assert request.headers["content-type"].startswith("multipart/form-data;")
        if attempts == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "retry",
                    "parameters": {"retry_after": 0},
                },
            )
        return httpx.Response(
            200,
            json={"ok": True, "result": {"message_id": 7}},
        )

    async def no_sleep(_delay: float) -> None:
        pass

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI(
        secret,
        http_client=http,
        sleep=no_sleep,
        max_retries=1,
    )
    caplog.set_level(logging.INFO)
    try:
        result = await api.request(
            "sendDocument",
            {"chat_id": 111, "caption": "notes.txt"},
            files={"document": ("notes.txt", b"contents", "text/plain")},
        )
    finally:
        await api.close()
        await http.aclose()

    assert result == {"message_id": 7}
    assert attempts == 2
    assert all(b"notes.txt" in body and b"contents" in body for body in bodies)
    assert secret not in caplog.text


async def test_bot_api_invalid_token_bubbles_without_secret() -> None:
    secret = "123456:very-secret-token"

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={
                "ok": False,
                "error_code": 401,
                "description": "Unauthorized",
            },
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI(secret, http_client=http, max_retries=0)
    try:
        with pytest.raises(TelegramAPIError) as caught:
            await api.request("getMe")
    finally:
        await api.close()
        await http.aclose()

    assert caught.value.error_code == 401
    assert secret not in str(caught.value)


async def test_bot_api_uses_bounded_backoff_for_transport_and_server_failures() -> None:
    attempts = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(
                503,
                json={
                    "ok": False,
                    "error_code": 503,
                    "description": "Unavailable",
                },
            )
        if attempts == 2:
            raise httpx.ConnectError("unavailable", request=request)
        if attempts == 3:
            return httpx.Response(502, content=b"bad gateway")
        return httpx.Response(200, json={"ok": True, "result": True})

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI(
        "token",
        http_client=http,
        sleep=fake_sleep,
        max_retries=3,
        initial_backoff=0.25,
        max_backoff=0.5,
    )
    try:
        assert await api.request("deleteWebhook") is True
    finally:
        await api.close()
        await http.aclose()

    assert attempts == 4
    assert delays == [0.25, 0.5, 0.5]


async def test_bot_api_stream_enforces_limit_without_size_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telegram_module, "TELEGRAM_FILE_LIMIT", 4)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {"file_path": "documents/file.bin"},
                },
            )
        return httpx.Response(200, stream=httpx.ByteStream(b"12345"))

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI("token", http_client=http)
    try:
        with pytest.raises(TelegramFileTooLarge):
            await api.get_file("file-id")
    finally:
        await api.close()
        await http.aclose()


async def test_bot_api_file_download_honors_retry_after() -> None:
    download_attempts = 0
    delays: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal download_attempts
        if request.url.path.endswith("/getFile"):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": {"file_path": "documents/file.bin"},
                },
            )
        download_attempts += 1
        if download_attempts == 1:
            return httpx.Response(
                429,
                json={
                    "ok": False,
                    "error_code": 429,
                    "description": "Too Many Requests",
                    "parameters": {"retry_after": 3},
                },
            )
        return httpx.Response(200, content=b"contents")

    async def fake_sleep(delay: float) -> None:
        delays.append(delay)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    api = TelegramBotAPI(
        "token",
        http_client=http,
        sleep=fake_sleep,
        max_retries=1,
    )
    try:
        assert await api.get_file("file-id") == b"contents"
    finally:
        await api.close()
        await http.aclose()

    assert download_attempts == 2
    assert delays == [3.0]


async def test_start_drops_backlog_then_advances_poll_offset() -> None:
    received: list[InboundMessage] = []
    api = FakeTelegramAPI([[_message_update(10, text="new message")]])

    async def on_message(_adapter: Any, message: InboundMessage) -> None:
        received.append(message)

    adapter = await _start_adapter(api, on_message=on_message)
    try:
        await _wait_for(lambda: len(received) == 1)
        await _wait_for(lambda: len(_requests(api, "getUpdates")) >= 2)
    finally:
        await adapter.stop()

    assert [method for method, _payload, _timeout in api.requests[:3]] == [
        "getMe",
        "deleteWebhook",
        "getUpdates",
    ]
    assert _requests(api, "deleteWebhook") == [{"drop_pending_updates": True}]
    polls = _requests(api, "getUpdates")
    assert polls[0]["allowed_updates"] == ["message", "callback_query"]
    assert "offset" not in polls[0]
    assert polls[1]["offset"] == 11
    assert received[0].conversation == ConversationRef("telegram", "999", "111")
    assert received[0].actor.id == "111"
    assert api.closed


async def test_private_allowlist_and_topic_filters() -> None:
    received: list[InboundMessage] = []
    api = FakeTelegramAPI()

    async def on_message(_adapter: Any, message: InboundMessage) -> None:
        received.append(message)

    adapter = await _start_adapter(api, on_message=on_message)
    try:
        await adapter.handle_update(_message_update(1, chat_type="group", text="group"))
        await adapter.handle_update(_message_update(2, user_id=222, text="not allowed"))
        await adapter.handle_update(_message_update(3, is_bot=True, text="bot"))
        await adapter.handle_update(
            _message_update(4, message_thread_id=7, text="topic")
        )
        await adapter.handle_update(_message_update(5, text="allowed"))
    finally:
        await adapter.stop()

    assert [message.text for message in received] == ["allowed"]


async def test_non_allowlisted_sender_is_logged_with_user_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    received: list[InboundMessage] = []
    api = FakeTelegramAPI()

    async def on_message(_adapter: Any, message: InboundMessage) -> None:
        received.append(message)

    caplog.set_level(logging.WARNING, logger="kimi_bridge.platforms.telegram")
    adapter = await _start_adapter(api, on_message=on_message)
    try:
        await adapter.handle_update(
            _message_update(1, user_id=222, text="not allowed")
        )
        await adapter.handle_update(_message_update(2, text="allowed"))
    finally:
        await adapter.stop()

    assert [message.text for message in received] == ["allowed"]
    warnings = [
        record
        for record in caplog.records
        if record.name == "kimi_bridge.platforms.telegram"
        and "non-allowlisted Telegram user" in record.getMessage()
    ]
    assert len(warnings) == 1
    assert "(user_id=222)" in warnings[0].getMessage()
    assert "[telegram].allowed_users" in warnings[0].getMessage()


async def test_non_allowlisted_callback_query_is_logged_with_user_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    conversation = ConversationRef("telegram", "999", "111")
    caplog.set_level(logging.WARNING, logger="kimi_bridge.platforms.telegram")
    try:
        message = await adapter.present_interaction(conversation, _approval_prompt())
        callback_data = _button_data(_latest_markup(api), "Approve")
        await adapter.handle_update(
            _callback_update(
                1,
                data=callback_data,
                message_id=int(message.message_id),
                user_id=222,
                chat_id=111,
            )
        )
    finally:
        await adapter.stop()

    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.name == "kimi_bridge.platforms.telegram"
        and "non-allowlisted Telegram user" in record.getMessage()
    ]
    assert len(warnings) == 1
    assert "callback query" in warnings[0]
    assert "(user_id=222)" in warnings[0]


async def test_send_and_edit_are_plain_persistent_messages() -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    conversation = ConversationRef("telegram", "999", "111")
    try:
        message = await adapter.send_text(conversation, "hello")
        await adapter.edit_text(message, "updated")
    finally:
        await adapter.stop()

    assert adapter.message_limit == TELEGRAM_TEXT_LIMIT
    assert adapter.message_edit_limit is None
    assert _requests(api, "sendMessage")[-1] == {
        "chat_id": 111,
        "text": "hello",
    }
    assert _requests(api, "editMessageText")[-1] == {
        "chat_id": 111,
        "message_id": 100,
        "text": "updated",
    }


async def test_outbound_image_is_photo_and_everything_else_is_document() -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    conversation = ConversationRef("telegram", "999", "111")
    try:
        photo = await adapter.send_file(
            conversation, OutboundFile("photo.png", b"png", "image/png")
        )
        video = await adapter.send_file(
            conversation, OutboundFile("demo.mp4", b"mp4", "video/mp4")
        )
        document = await adapter.send_file(
            conversation, OutboundFile("notes.txt", b"notes", "text/plain")
        )
    finally:
        await adapter.stop()

    assert [photo.message_id, video.message_id, document.message_id] == [
        "100",
        "101",
        "102",
    ]
    assert api.uploads == [
        ("sendPhoto", {"photo": ("photo.png", b"png", "image/png")}),
        (
            "sendDocument",
            {"document": ("demo.mp4", b"mp4", "video/mp4")},
        ),
        (
            "sendDocument",
            {"document": ("notes.txt", b"notes", "text/plain")},
        ),
    ]
    assert _requests(api, "sendPhoto") == [
        {"chat_id": 111, "caption": "photo.png"}
    ]
    assert [item["caption"] for item in _requests(api, "sendDocument")] == [
        "demo.mp4",
        "notes.txt",
    ]


async def test_outbound_upload_limits_are_explicit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(telegram_module, "TELEGRAM_PHOTO_UPLOAD_LIMIT", 3)
    monkeypatch.setattr(telegram_module, "TELEGRAM_DOCUMENT_UPLOAD_LIMIT", 4)
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    conversation = ConversationRef("telegram", "999", "111")
    try:
        with pytest.raises(TelegramFileTooLarge, match="photos"):
            await adapter.send_file(
                conversation,
                OutboundFile("photo.png", b"four", "image/png"),
            )
        with pytest.raises(TelegramFileTooLarge, match="documents"):
            await adapter.send_file(
                conversation,
                OutboundFile("notes.txt", b"12345", "text/plain"),
            )
    finally:
        await adapter.stop()

    assert api.uploads == []


async def test_photo_document_and_unsupported_media_normalization() -> None:
    received: list[InboundMessage] = []
    api = FakeTelegramAPI()
    api.files = {"photo-large": b"jpeg", "document": b"contents"}

    async def on_message(_adapter: Any, message: InboundMessage) -> None:
        received.append(message)

    adapter = await _start_adapter(api, on_message=on_message)
    try:
        await adapter.handle_update(
            _message_update(
                1,
                text=None,
                caption="look",
                photo=[
                    {
                        "file_id": "photo-small",
                        "file_unique_id": "small",
                        "width": 100,
                        "height": 100,
                        "file_size": 10,
                    },
                    {
                        "file_id": "photo-large",
                        "file_unique_id": "large",
                        "width": 1000,
                        "height": 1000,
                        "file_size": 100,
                    },
                ],
            )
        )
        await adapter.handle_update(
            _message_update(
                2,
                text=None,
                caption="read",
                document={
                    "file_id": "document",
                    "file_unique_id": "document-unique",
                    "file_name": "notes.txt",
                    "mime_type": "text/plain",
                    "file_size": 8,
                },
            )
        )
        await adapter.handle_update(
            _message_update(
                3,
                text=None,
                document={
                    "file_id": "too-large",
                    "file_unique_id": "large",
                    "file_size": TELEGRAM_FILE_LIMIT + 1,
                },
            )
        )
        await adapter.handle_update(
            _message_update(4, text=None, media_group_id="album-1", photo=[])
        )
        await adapter.handle_update(
            _message_update(5, text=None, media_group_id="album-1", photo=[])
        )
        await adapter.handle_update(
            _message_update(6, text=None, video={"file_id": "video"})
        )
    finally:
        await adapter.stop()

    assert api.file_requests == [("photo-large", 100), ("document", 8)]
    assert received[0].text == "look"
    assert received[0].images[0].data == b"jpeg"
    assert received[0].images[0].media_type == "image/jpeg"
    assert received[1].text == "read"
    assert received[1].files[0].data == b"contents"
    assert received[1].files[0].name == "notes.txt"
    assert received[1].files[0].media_type == "text/plain"
    notices = _requests(api, "sendMessage")
    assert len(notices) == 3


@pytest.mark.parametrize(
    ("label", "decision"),
    [
        ("Approve", "approved"),
        ("Reject", "rejected"),
        ("Cancel", "cancelled"),
    ],
)
async def test_approval_callback_is_acknowledged_before_delivery_and_goes_stale(
    label: str, decision: ApprovalDecision
) -> None:
    api = FakeTelegramAPI()
    delivered: list[InboundInteraction] = []

    async def on_interaction(_adapter: Any, interaction: InboundInteraction) -> None:
        api.events.append("handler:interaction")
        delivered.append(interaction)

    adapter = await _start_adapter(api, on_interaction=on_interaction)
    conversation = ConversationRef("telegram", "999", "111")
    try:
        message = await adapter.present_interaction(conversation, _approval_prompt())
        markup = _latest_markup(api)
        callback_data = _button_data(markup, label)
        assert len(callback_data.encode("utf-8")) <= 64
        api.events.clear()

        await adapter.handle_update(
            _callback_update(1, data=callback_data, message_id=int(message.message_id))
        )
        await adapter.finish_interaction(
            message,
            InteractionOutcome(state="completed", detail="Approved"),
        )
        await adapter.handle_update(
            _callback_update(2, data=callback_data, message_id=int(message.message_id))
        )
        await adapter.handle_update(
            _callback_update(
                3,
                data=callback_data,
                message_id=int(message.message_id),
                user_id=222,
                chat_id=222,
            )
        )
    finally:
        await adapter.stop()

    assert api.events.index("api:answerCallbackQuery") < api.events.index(
        "handler:interaction"
    )
    assert delivered[0].interaction_id == "interaction-approval"
    assert delivered[0].response == ApprovalResponse(decision)
    assert delivered[1].interaction_id is None
    assert delivered[1].response is None
    assert len(delivered) == 2


@pytest.mark.parametrize(
    "outcome",
    [
        InteractionOutcome(state="timed_out", detail="Expired"),
        InteractionOutcome(state="cancelled", detail="Stopped"),
    ],
)
async def test_question_terminal_outcomes_clear_callbacks_and_custom_reply(
    outcome: InteractionOutcome,
) -> None:
    api = FakeTelegramAPI()
    stale: list[InboundInteraction] = []

    async def on_interaction(_adapter: Any, interaction: InboundInteraction) -> None:
        stale.append(interaction)

    adapter = await _start_adapter(api, on_interaction=on_interaction)
    conversation = ConversationRef("telegram", "999", "111")
    prompt = QuestionPrompt(
        interaction_id="interaction-terminal",
        request=QuestionRequest(
            id="question-terminal",
            session_id="session-1",
            questions=(
                Question(
                    id="answer",
                    text="Answer this",
                    options=(QuestionOption("fixed", "Fixed"),),
                    allow_other=True,
                ),
            ),
        ),
        session_title="Terminal test",
        workspace="/tmp/project",
    )
    try:
        await adapter.handle_update(_message_update(1, text="initial"))
        message = await adapter.present_interaction(conversation, prompt)
        markup = _latest_markup(api)
        stale_data = _button_data(markup, "Skip")
        other_data = _button_data(markup, "Other")
        await adapter.handle_update(
            _callback_update(
                2,
                data=other_data,
                message_id=int(message.message_id),
            )
        )
        force_reply_id = api.sent_message_ids[-1]

        await adapter.finish_interaction(message, outcome)
        await adapter.handle_update(
            _callback_update(
                3,
                data=stale_data,
                message_id=int(message.message_id),
            )
        )
        await adapter.handle_update(
            _message_update(
                4,
                text="too late",
                reply_to_message_id=force_reply_id,
            )
        )
    finally:
        await adapter.stop()

    terminal_edits = _requests(api, "editMessageText")
    assert terminal_edits[-1]["reply_markup"] == {"inline_keyboard": []}
    assert len(stale) == 1
    assert stale[0].interaction_id is None
    assert stale[0].response is None


@pytest.mark.parametrize(
    "description",
    [
        "Bad Request: message is not modified",
        "Bad Request: message to edit not found",
        "Bad Request: message can't be edited",
    ],
)
async def test_terminal_interaction_tolerates_known_stale_message_errors(
    description: str,
) -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    try:
        message = await adapter.present_interaction(
            ConversationRef("telegram", "999", "111"),
            _approval_prompt(),
        )
        api.edit_error = TelegramAPIError("editMessageText", 400, description)
        await adapter.finish_interaction(
            message,
            InteractionOutcome(state="stale", detail="Expired"),
        )
    finally:
        await adapter.stop()


async def test_terminal_interaction_does_not_swallow_other_edit_errors() -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    try:
        message = await adapter.present_interaction(
            ConversationRef("telegram", "999", "111"),
            _approval_prompt(),
        )
        api.edit_error = TelegramAPIError(
            "editMessageText", 400, "Bad Request: chat not found"
        )
        with pytest.raises(TelegramAPIError, match="chat not found"):
            await adapter.finish_interaction(
                message,
                InteractionOutcome(state="stale", detail="Expired"),
            )
    finally:
        await adapter.stop()


async def test_question_wizard_collects_every_answer_shape_and_blocks_text() -> None:
    api = FakeTelegramAPI()
    inbound: list[InboundMessage] = []
    delivered: list[InboundInteraction] = []

    async def on_message(_adapter: Any, message: InboundMessage) -> None:
        inbound.append(message)

    async def on_interaction(_adapter: Any, interaction: InboundInteraction) -> None:
        delivered.append(interaction)

    adapter = await _start_adapter(
        api,
        on_message=on_message,
        on_interaction=on_interaction,
    )
    try:
        await adapter.handle_update(_message_update(1, text="initial"))
        inbound.clear()
        message = await adapter.present_interaction(
            ConversationRef("telegram", "999", "111"),
            _question_prompt(),
        )
        message_id = int(message.message_id)
        callback_id = 10

        async def click(label: str) -> None:
            nonlocal callback_id
            data = _button_data(_latest_markup(api), label)
            await adapter.handle_update(
                _callback_update(callback_id, data=data, message_id=message_id)
            )
            callback_id += 1

        await click("A")
        await click("X")
        await click("Y")
        await click("Done")
        await click("Custom answer")
        first_force_reply = api.sent_message_ids[-1]

        await adapter.handle_update(_message_update(20, text="not a reply"))
        await adapter.handle_update(_message_update(21, text="/help"))
        await adapter.handle_update(
            _message_update(
                22,
                text="custom one",
                reply_to_message_id=first_force_reply,
            )
        )

        await click("Left")
        await click("Other")
        second_force_reply = api.sent_message_ids[-1]
        await adapter.handle_update(
            _message_update(
                23,
                text="custom many",
                reply_to_message_id=second_force_reply,
            )
        )
        await click("Skip")
    finally:
        await adapter.stop()

    assert [message.text for message in inbound] == ["/help"]
    assert len(delivered) == 1
    assert delivered[0].interaction_id == "interaction-question"
    assert delivered[0].response == QuestionResponse(
        (
            SingleChoiceAnswer("single", "a"),
            MultipleChoiceAnswer("multi", ("x", "y")),
            OtherAnswer("other", "custom one"),
            MultipleChoiceWithOtherAnswer("multi-other", ("left",), "custom many"),
            SkippedAnswer("skip"),
        )
    )
    assert any(
        payload.get("reply_markup", {}).get("force_reply") is True
        for payload in _requests(api, "sendMessage")
    )


async def test_old_callback_after_adapter_restart_uses_stale_path() -> None:
    first_api = FakeTelegramAPI()
    first = await _start_adapter(first_api)
    conversation = ConversationRef("telegram", "999", "111")
    try:
        message = await first.present_interaction(conversation, _approval_prompt())
        old_data = _button_data(_latest_markup(first_api), "Reject")
    finally:
        await first.stop()

    second_api = FakeTelegramAPI()
    stale: list[InboundInteraction] = []

    async def on_interaction(
        adapter: TelegramAdapter, interaction: InboundInteraction
    ) -> None:
        stale.append(interaction)
        await adapter.finish_interaction(
            interaction.source,
            InteractionOutcome(state="stale", detail="Expired"),
        )

    second = await _start_adapter(second_api, on_interaction=on_interaction)
    try:
        await second.handle_update(
            _callback_update(50, data=old_data, message_id=int(message.message_id))
        )
    finally:
        await second.stop()

    assert len(stale) == 1
    assert stale[0].interaction_id is None
    assert stale[0].response is None
    assert _requests(second_api, "editMessageText")[-1]["reply_markup"] == {
        "inline_keyboard": []
    }


def test_approval_text_includes_plan_preview_and_skips_json_summary() -> None:
    prompt = _approval_prompt()
    prompt = ApprovalPrompt(
        interaction_id=prompt.interaction_id,
        request=ApprovalRequest(
            id=prompt.request.id,
            session_id=prompt.request.session_id,
            tool_name="ExitPlanMode",
            action="Presenting plan and exiting plan mode",
            input_display={"path": "/home/u/.kimi-code/sessions/x/plans/p.md"},
        ),
        session_title=prompt.session_title,
        workspace=prompt.workspace,
        plan_preview="# Plan\n\nDo the thing.",
    )

    text = telegram_module._approval_text(prompt)

    assert "Plan review" in text
    assert "ExitPlanMode" not in text
    assert "Plan:" in text
    assert "# Plan" in text
    assert "p.md" not in text


def test_approval_text_formats_commands_and_diffs_without_raw_json() -> None:
    base = _approval_prompt()
    command_prompt = ApprovalPrompt(
        interaction_id=base.interaction_id,
        request=ApprovalRequest(
            id=base.request.id,
            session_id=base.request.session_id,
            tool_name="Bash",
            action="Approval required",
            input_display={"command": "pytest -q"},
        ),
        session_title=base.session_title,
        workspace=base.workspace,
    )
    command_text = telegram_module._approval_text(command_prompt)
    assert "Command:\npytest -q" in command_text
    assert '{"command"' not in command_text
    assert "Action: Approval required" not in command_text

    diff_prompt = ApprovalPrompt(
        interaction_id=base.interaction_id,
        request=ApprovalRequest(
            id=base.request.id,
            session_id=base.request.session_id,
            tool_name="Edit",
            action="Edit file",
            input_display={"path": "app.py", "before": "a = 1\n", "after": "a = 2\n"},
        ),
        session_title=base.session_title,
        workspace=base.workspace,
    )
    diff_text = telegram_module._approval_text(diff_prompt)
    assert "Diff (app.py):" in diff_text
    assert "-a = 1" in diff_text and "+a = 2" in diff_text
    assert '"old_string"' not in diff_text and '"before"' not in diff_text

    newline_prompt = ApprovalPrompt(
        interaction_id=base.interaction_id,
        request=ApprovalRequest(
            id=base.request.id,
            session_id=base.request.session_id,
            tool_name="Edit",
            action="Edit file",
            input_display={
                "path": "script.sh",
                "before": "#!/bin/sh\nexit 0\n",
                "after": "#!/bin/sh\nexit 0",
            },
        ),
        session_title=base.session_title,
        workspace=base.workspace,
    )
    newline_text = telegram_module._approval_text(newline_prompt)
    assert "Diff (script.sh):" in newline_text
    assert "Line endings or trailing newline changed." in newline_text
    assert "Before:" in newline_text and "After:" in newline_text


async def test_restore_telegram_conversation_restores_interaction_recipient() -> None:
    api = FakeTelegramAPI()
    adapter = await _start_adapter(api)
    conversation = ConversationRef("telegram", "999", "111")
    actor = ActorRef("111")
    try:
        assert adapter.restore_conversation(conversation, actor)
        await adapter.present_interaction(conversation, _question_prompt())
        assert _requests(api, "sendMessage")[-1]["chat_id"] == 111
        assert not adapter.restore_conversation(ConversationRef("telegram", "999", "222"), ActorRef("222"))
        assert not adapter.restore_conversation(ConversationRef("qq", "999", "111"), actor)
        assert not adapter.restore_conversation(ConversationRef("telegram", "old-bot", "111"), actor)
    finally:
        await adapter.stop()
