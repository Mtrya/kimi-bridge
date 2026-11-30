from __future__ import annotations

from pathlib import Path

import pytest

from kimi_bridge.kimi_server import (
    AgentActivity,
    KimiServerClient,
    SessionActivity,
    TodoItem,
)
from kimi_bridge.kimi_server.activity import ActivityProjection
from test_kimi_turns import _item, _page, _turn
from test_kimi_server import (
    FakeHttpClient,
    FakeWebSocket,
    FakeWebSocketConnect,
    _task_payload,
)
from test_router import FakeAdapter, FakeKimiClient, _message, _control_session
from test_session_controls import _router


def _agent(identifier: str, **fields):
    return {
        "type": "agent",
        "session_id": "session-1",
        "agent_id": identifier,
        "status": "running",
        "compacting": False,
        **fields,
    }


def _tasks(owner: str, *tasks):
    return {
        "type": "task.list",
        "session_id": "session-1",
        "agent_id": owner,
        "tasks": list(tasks),
    }


def _nested_frames():
    return [
        _agent("main", model="kimi-code/k3"),
        _tasks(
            "main",
            {
                **_task_payload("child-task"),
                "kind": "subagent",
                "child_agent_id": "child",
                "description": "Inspect source",
                "detached": False,
            },
        ),
        _agent("child", model="small"),
        _tasks(
            "child",
            {
                **_task_payload("nested-task"),
                "kind": "subagent",
                "child_agent_id": "grandchild",
                "description": "Inspect tests",
                "detached": False,
            },
        ),
        _agent("grandchild"),
        _tasks("grandchild", {**_task_payload("shell-task"), "detached": False}),
        {
            "type": "todo",
            "session_id": "session-1",
            "agent_id": "child",
            "items": [
                {"title": "Read", "status": "done"},
                {"title": "Change", "status": "in_progress"},
                {"title": "Check", "status": "pending"},
            ],
        },
    ]


def _activity_socket(socket_type=FakeWebSocket, *, terminal=False, **kwargs):
    main_task = {
        **_task_payload("child-task"),
        "kind": "subagent",
        "child_agent_id": "child",
        "description": "Inspect source",
        "detached": False,
    }
    child_task = {
        **_task_payload("nested-task"),
        "kind": "subagent",
        "child_agent_id": "grandchild",
        "description": "Inspect tests",
        "detached": False,
    }
    shell_task = _task_payload(
        "shell-task",
        status="ended" if terminal else "running",
        outcome="completed" if terminal else None,
    )
    activity = {
        "main": [_agent("main", model="kimi-code/k3"), _tasks("main", main_task)],
        "child": [
            _agent("child", model="small"),
            _tasks("child", child_task),
            {
                "type": "todo",
                "session_id": "session-1",
                "agent_id": "child",
                "items": [
                    {"title": "Read", "status": "done"},
                    {"title": "Change", "status": "in_progress"},
                    {"title": "Check", "status": "pending"},
                ],
            },
        ],
        "grandchild": [
            _agent("grandchild"),
            _tasks("grandchild", {**shell_task, "detached": False}),
        ],
    }
    if terminal:
        activity["grandchild"] = [
            _agent("grandchild"),
            {
                "type": "task",
                "session_id": "session-1",
                "agent_id": "grandchild",
                **shell_task,
            },
            {
                "type": "todo",
                "session_id": "session-1",
                "agent_id": "grandchild",
                "items": [],
            },
        ]

    def page(agent_id, parent=None):
        items = []
        if parent is not None:
            items.append(
                _item(
                    f"agent-tool-{agent_id}",
                    "tool_call",
                    name="Agent",
                    agent_refs=[{"agent_id": parent, "role": "child"}],
                )
            )
        return _page([_turn(f"turn-{agent_id}", items=items)], agent_id=agent_id)

    return socket_type(
        agent_burst=False,
        activity_frames=activity,
        pages={
            "main": [page("main", "child")],
            "child": [page("child", "grandchild")],
            "grandchild": [page("grandchild")],
        },
        **kwargs,
    )


def test_activity_projects_nested_ownership_and_replacement_snapshots():
    projection = ActivityProjection("session-1")
    for frame in _nested_frames():
        assert projection.apply(frame)
    activity = projection.snapshot()
    agents = {agent.id: agent for agent in activity.agents}
    assert agents["child"].parent_id == "main"
    assert agents["grandchild"].parent_id == "child"
    assert agents["grandchild"].model is None
    assert agents["grandchild"].task.id == "nested-task"
    assert agents["child"].assignment == "Inspect source"
    assert [item.status for item in agents["child"].todos] == [
        "done",
        "in_progress",
        "pending",
    ]
    projection.apply(_tasks("child"))
    projection.apply(
        {"type": "todo", "session_id": "session-1", "agent_id": "child", "items": []}
    )
    assert all(task.id != "nested-task" for task in projection.snapshot().tasks)
    assert (
        next(
            agent for agent in projection.snapshot().agents if agent.id == "child"
        ).todos
        == ()
    )
    assert not projection.apply({**_agent("foreign"), "session_id": "other"})
    assert ActivityProjection("session-1").snapshot().agents == ()


@pytest.mark.parametrize(
    "kind, task_id, owner",
    [
        ("task.watch", "shell-task", "grandchild"),
        ("task.stop", "shell-task", "grandchild"),
        ("task.background", "nested-task", "child"),
    ],
)
async def test_native_task_controls_use_discovered_owner(kind, task_id, owner):
    listing = _activity_socket()
    task = {**_task_payload(task_id), "detached": True}
    command = FakeWebSocket(
        task_responses=[{"type": "response", "code": 0, "task": task}],
    )
    async with KimiServerClient(
        "http://127.0.0.1:43123",
        "token",
        http_client=FakeHttpClient([]),
        ws_connect=FakeWebSocketConnect([listing, command]),
    ) as client:
        await client.inspect_activity("session-1")
        # Reuse the projected activity to isolate the subsequent native command.
        if kind == "task.background":
            listing2 = _activity_socket()
            client._ws_connect = FakeWebSocketConnect([listing2, command])
            assert (
                await client.background_agent("session-1", "grandchild")
                == "backgrounded"
            )
        elif kind == "task.watch":
            assert (
                await client.get_task("session-1", task_id, output_bytes=0)
            ).owner_agent_id == owner
        else:
            assert await client.cancel_task("session-1", task_id)
    request = next(frame for frame in command.sent if frame["type"] == kind)
    assert (request["session_id"], request["agent_id"], request["task_id"]) == (
        "session-1",
        owner,
        task_id,
    )
    assert [
        frame["agent_ids"]
        for frame in listing.sent
        if frame["type"] == "subscribe"
    ] == [["main"], ["child"], ["grandchild"]]


@pytest.mark.parametrize(
    "before_detached, status, code, expected",
    [
        (False, "running", 0, "backgrounded"),
        (True, "running", 0, "already_background"),
        (False, "ended", 0, "ended"),
        (False, "running", 40933, "unsupported"),
    ],
)
async def test_background_outcomes_follow_native_acknowledgement(
    before_detached, status, code, expected
):
    before = {**_task_payload("task-1"), "detached": before_detached}
    after = {**before, "detached": True, "status": status}
    if status == "ended":
        after["outcome"] = "completed"
    listing = FakeWebSocket(tasks=[before])
    command = FakeWebSocket(
        task_responses=[{"type": "response", "code": code, "task": after}],
    )
    async with KimiServerClient(
        "http://127.0.0.1:43123",
        "token",
        http_client=FakeHttpClient([]),
        ws_connect=FakeWebSocketConnect([listing, command]),
    ) as client:
        assert await client.background_task("session-1", "task-1") == expected


class ActivityClient(FakeKimiClient):
    def __init__(self):
        super().__init__()
        self.sessions = [_control_session()]
        self.activity = SessionActivity(
            "session-control",
            (
                AgentActivity("main", "running", todos=(TodoItem("Main", "pending"),)),
                AgentActivity(
                    "child",
                    "running",
                    "small",
                    "main",
                    "Inspect",
                    todos=(
                        TodoItem("Read", "done"),
                        TodoItem("Change", "in_progress"),
                        TodoItem("Check", "pending"),
                    ),
                ),
            ),
            (),
        )
        self.background_calls = []

    async def inspect_activity(self, session_id):
        return self.activity

    async def background_agent(self, session_id, agent_id):
        self.background_calls.append((session_id, agent_id))
        return "backgrounded"

    async def background_task(self, session_id, task_id):
        self.background_calls.append((session_id, task_id))
        return "already_background"


async def test_agent_commands_scope_choices_and_todos_without_submitting(
    tmp_path: Path,
):
    client = ActivityClient()
    router, _ = _router(tmp_path, client)
    adapter = FakeAdapter()
    try:
        await router.handle_inbound(adapter, _message("/agents"))
        agents_list = adapter.sent[-1][2]
        assert "Main agent" in agents_list and "Inspect" in agents_list
        assert "child" not in agents_list
        await router.handle_inbound(adapter, _message("/agents show 2"))
        assert "Agent ID: `child`" in adapter.sent[-1][2] and "Inspect" in adapter.sent[-1][2]
        await router.handle_inbound(adapter, _message("/todos"))
        assert "Main" in adapter.sent[-1][2] and "Read" not in adapter.sent[-1][2]
        assert "Agent main" not in adapter.sent[-1][2]
        await router.handle_inbound(adapter, _message("/todos all"))
        assert all(marker in adapter.sent[-1][2] for marker in ("1/3", "✓", "→", "○"))
        assert "Main agent" in adapter.sent[-1][2] and "Inspect" in adapter.sent[-1][2]
        assert "child" not in adapter.sent[-1][2]
        await router.handle_inbound(adapter, _message("/agents background 2"))
        assert "moved to background" in adapter.sent[-1][2]
        assert "Inspect" in adapter.sent[-1][2] and "child" not in adapter.sent[-1][2]
        await router.handle_inbound(adapter, _message("/new"))
        await router.handle_inbound(adapter, _message("/agents background 2"))
    finally:
        await router.close()
    assert client.background_calls == [("session-control", "child")]
    assert not client.prompts


def test_terminal_activity_is_visible_once_then_retired():
    projection = ActivityProjection("session-1")
    projection.apply(_agent("main"))
    projection.apply(
        _tasks(
            "main",
            {
                **_task_payload("child-task"),
                "kind": "subagent",
                "child_agent_id": "child",
            },
        )
    )
    projection.apply(_agent("child"))
    projection.apply(
        {
            "type": "task",
            "session_id": "session-1",
            "agent_id": "main",
            **_task_payload("child-task", status="ended", outcome="completed"),
            "kind": "subagent",
            "child_agent_id": "child",
        }
    )
    terminal = projection.snapshot()
    assert terminal.tasks[0].status == "completed"
    assert (
        next(agent for agent in terminal.agents if agent.id == "child").status
        == "completed"
    )
    projection.apply(_agent("main", status="idle"))
    assert projection.snapshot().tasks == ()
    assert all(agent.id != "child" for agent in projection.snapshot().agents)


async def test_task_stop_refreshes_unknown_child_owner_after_native_not_found():
    missing = FakeWebSocket(
        task_responses=[{"type": "response", "code": 40406, "msg": "missing"}],
    )
    listing = _activity_socket()
    stopped = FakeWebSocket()
    async with KimiServerClient(
        "http://127.0.0.1:43123",
        "token",
        http_client=FakeHttpClient([]),
        ws_connect=FakeWebSocketConnect([missing, listing, stopped]),
    ) as client:
        assert await client.cancel_task("session-1", "shell-task")
    assert (
        next(frame for frame in missing.sent if frame["type"] == "task.stop")[
            "agent_id"
        ]
        == "main"
    )
    assert (
        next(frame for frame in stopped.sent if frame["type"] == "task.stop")[
            "agent_id"
        ]
        == "grandchild"
    )


@pytest.mark.parametrize("discovery", ["inspection", "subscription"])
async def test_native_discovery_remembers_terminal_nested_owner_before_projection_prunes(
    discovery,
):
    listing = _activity_socket(terminal=True)
    watched = FakeWebSocket()
    async with KimiServerClient(
        "http://127.0.0.1:43123",
        "token",
        http_client=FakeHttpClient([]),
        ws_connect=FakeWebSocketConnect([listing, watched]),
    ) as client:
        stream = None
        try:
            if discovery == "inspection":
                activity = await client.inspect_activity("session-1")
            else:
                from kimi_bridge.kimi_server import ActivityUpdate

                stream = client.subscribe_events("session-1", include_activity=True)
                async for event in stream:
                    if isinstance(event, ActivityUpdate):
                        activity = event.activity
                        break
            assert all(task.id != "shell-task" for task in activity.tasks)
            task = await client.get_task("session-1", "shell-task", output_bytes=0)
            assert task.owner_agent_id == "grandchild"
        finally:
            if stream is not None:
                await stream.aclose()
    assert (
        next(frame for frame in watched.sent if frame["type"] == "task.watch")[
            "agent_id"
        ]
        == "grandchild"
    )


async def test_unknown_owner_retry_closes_each_exchange_and_has_own_timeout():
    import asyncio
    import json

    sockets = []

    class SlowSocket(FakeWebSocket):
        opened = False

        async def __aenter__(self):
            assert all(not other.opened for other in sockets)
            self.opened = True
            return self

        async def __aexit__(self, *_):
            self.opened = False

        async def send(self, raw_frame):
            if json.loads(raw_frame)["type"] in {"task.stop", "subscribe"}:
                await asyncio.sleep(0.05)
            await super().send(raw_frame)

    missing = SlowSocket(
        task_responses=[{"type": "response", "code": 40406, "msg": "missing"}],
    )
    listing = _activity_socket(SlowSocket)
    stopped = SlowSocket()
    sockets.extend([missing, listing, stopped])
    async with KimiServerClient(
        "http://127.0.0.1:43123",
        "token",
        http_client=FakeHttpClient([]),
        ws_connect=FakeWebSocketConnect(sockets),
        timeout=0.35,
    ) as client:
        assert await client.cancel_task("session-1", "shell-task")
    assert all(not socket.opened for socket in sockets)
