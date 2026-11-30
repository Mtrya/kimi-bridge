"""Pure text formatting and event-snapshot helpers for the router."""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any

from ..kimi_server import (
    AgentActivity,
    FileContext,
    GoalActivity,
    GoalInfo,
    KimiServerAPIError,
    KimiServerOperationError,
    KimiServerProtocolError,
    KimiServerTransportError,
    ModelInfo,
    PromptQueue,
    SecondaryModelConfig,
    SessionNotice,
    SessionProfile,
    SessionStatus,
    SessionUsage,
    SkillInfo,
    TaskInfo,
    TaskStatus,
    ToolInfo,
)
from ..platforms.base import InboundInteraction, InboundMessage


SESSION_TITLE_LIMIT = 80
OBSERVATION_SWITCH_TITLE_LIMIT = 48
TASK_DESCRIPTION_LIMIT = 100
TASK_COMMAND_LIMIT = 500
HISTORY_DEFAULT_COUNT = 10
HISTORY_MAX_COUNT = 50
HISTORY_RECAP_COUNT = 2
HISTORY_MESSAGE_LIMIT = 500
_TASK_STATUS_DISPLAY: dict[TaskStatus, tuple[int, str, str]] = {
    "running": (0, "●", "Running"),
    "failed": (1, "×", "Failed"),
    "cancelled": (2, "−", "Cancelled"),
    "completed": (3, "✓", "Completed"),
}
_BACKGROUND_OUTCOME_LABELS: dict[str, str] = {
    "backgrounded": "moved to background",
    "already_background": "already running in background",
    "ended": "already ended",
    "unsupported": "cannot be backgrounded",
}
_GOAL_STATUS_LABELS: dict[str, str] = {
    "active": "Active",
    "paused": "Paused",
    "blocked": "Blocked",
    "complete": "Completed",
}
_ATTACHMENT_TYPE_LABELS: dict[str, str] = {
    "image": "image",
    "image_url": "image",
    "video": "video",
    "video_url": "video",
    "audio": "audio",
    "input_audio": "audio",
    "file": "file",
}
_IDENTIFIER_RE = re.compile(r"[a-z0-9]+(?:[_-][a-z0-9]+)*")


def _session_label(session: dict[str, Any]) -> str:
    raw = session.get("title")
    if isinstance(raw, str) and raw.strip():
        return _title_from_text(raw)
    return "Untitled"


def _switch_command_target(title: str | None, session_id: str) -> str:
    if isinstance(title, str):
        collapsed = " ".join(title.split())
        if (
            collapsed
            and collapsed != session_id
            and len(collapsed) <= OBSERVATION_SWITCH_TITLE_LIMIT
            and not collapsed.isdecimal()
            and "`" not in collapsed
        ):
            return collapsed
    return session_id


def _switch_back_detail(title: str | None, session_id: str) -> str:
    target = _switch_command_target(title, session_id)
    if target != session_id:
        return f"Switch back with /switch {target} to answer."
    label = (
        _title_from_text(title)
        if isinstance(title, str) and title.strip()
        else "Untitled"
    )
    return f"Switch back to {label} with /switch {session_id} to answer."


def _format_operation_error_detail(exc: Exception) -> str:
    if isinstance(exc, KimiServerAPIError):
        return exc.message
    if isinstance(exc, KimiServerTransportError):
        return "Could not reach Kimi Code. Try again in a moment."
    if isinstance(exc, KimiServerProtocolError):
        return "Received an unexpected response from Kimi Code. Check the bridge logs."
    if isinstance(exc, KimiServerOperationError):
        return str(exc)
    return "An unexpected error occurred. Check the bridge logs."


def _format_background_outcome(outcome: str) -> str:
    return _BACKGROUND_OUTCOME_LABELS.get(outcome, outcome.replace("_", " "))


def _agent_label(agent: AgentActivity) -> str:
    if agent.id == "main":
        return "Main agent"
    if agent.assignment:
        return _truncate(_one_line(agent.assignment), 80)
    if agent.task is not None and agent.task.swarm_index is not None:
        return f"Subagent #{agent.task.swarm_index + 1}"
    return "Subagent"


def _humanize_identifier(value: str) -> str:
    stripped = value.strip()
    if _IDENTIFIER_RE.fullmatch(stripped):
        return stripped.replace("_", " ").replace("-", " ").capitalize()
    return value


def _attachment_label(part: dict[str, Any]) -> str:
    name = part.get("name") or part.get("file_name") or part.get("filename")
    if isinstance(name, str) and name:
        return name
    part_type = part.get("type")
    if isinstance(part_type, str) and part_type:
        return _ATTACHMENT_TYPE_LABELS.get(part_type, part_type.replace("_", " "))
    return "file"


def _format_prompt_queue(queue: PromptQueue) -> str:
    def preview(text: str) -> str:
        text = " ".join(text.split())
        return text if len(text) <= 180 else text[:180] + "…"

    active = queue.active
    lines = ["**Active prompt**"]
    lines.append(
        f"{preview(active.text)}\n{active.status.capitalize()} · {_inline_code(active.id)}"
        if active is not None else "None"
    )
    if not queue.waiting:
        lines.append("\nNo waiting prompts.")
    else:
        lines.append(f"\n**Waiting · {len(queue.waiting)}**")
    for index, prompt in enumerate(queue.waiting, 1):
        lines.append(f"{index}. **{preview(prompt.text)}**\n   {prompt.status.capitalize()}\n")
    return "\n".join(lines)


def _format_session_notice(notice: SessionNotice) -> str:
    label = "Kimi warning" if notice.kind == "warning" else "Kimi runtime error"
    code = f" ({notice.code})" if notice.code is not None else ""
    lines = [f"{label}{code}: {notice.message}"]
    if notice.kind == "error" and notice.retryable:
        lines.append("You can retry this request.")
    return "\n\n".join(lines)


def _format_observation_notice(title: str | None, session_id: str, text: str) -> str:
    heading = (
        _title_from_text(title)
        if isinstance(title, str) and title.strip()
        else "Untitled"
    )
    target = _switch_command_target(title, session_id)
    return f"**{heading}**\n\n{text}\n\n{_inline_code(f'/switch {target}')}"


def _format_goal_notice(goal: GoalActivity) -> str:
    heading = "✓ **Goal completed**" if goal.status == "complete" else "○ **Goal blocked**"
    return f"{heading}\n{_truncate(_one_line(goal.objective), 180)}"


def _format_task_notice(task: TaskInfo) -> str:
    _, icon, label = _TASK_STATUS_DISPLAY[task.status]
    return f"{icon} **{label}** · {task.kind}\n{_task_summary(task)}"


def _conversation_key(message: InboundMessage | InboundInteraction) -> str:
    conversation = message.conversation
    return f"{conversation.platform}:{conversation.bot_id}:{message.actor.id}"


def _title_from_message(message: InboundMessage) -> str:
    if message.text.strip():
        return _title_from_text(message.text)
    if message.files:
        return _title_from_text(f"File: {message.files[0].name}")
    if message.audios:
        return "Voice message"
    if message.videos:
        return "Video message"
    return "Image message"


def _title_from_text(text: str) -> str:
    collapsed = " ".join(text.split())
    return collapsed[:SESSION_TITLE_LIMIT]


def _chunk_text(text: str, limit: int | None) -> list[str]:
    if limit is None:
        return [text] if text else []
    if limit <= 0:
        raise ValueError("message limit must be positive")
    if not text:
        return []
    return [text[start : start + limit] for start in range(0, len(text), limit)]


def _format_sessions(sessions: list[dict[str, Any]]) -> str:
    if not sessions:
        return "No sessions found."
    rows: list[tuple[str, str, str, dict[str, Any]]] = [
        (
            session.get("title") or "Untitled",
            session.get("metadata", {}).get("cwd", "unknown workspace"),
            "busy" if session.get("busy") else "idle",
            session,
        )
        for session in sessions
    ]
    counts: dict[tuple[str, str, str], int] = {}
    for title, workspace, status, _session in rows:
        key = (title, workspace, status)
        counts[key] = counts.get(key, 0) + 1
    colliding_timestamps: dict[tuple[str, str, str, str], int] = {}
    for title, workspace, status, session in rows:
        if counts[(title, workspace, status)] > 1:
            updated = session.get("updated_at")
            ts_label = (
                _format_timestamp(updated)
                if updated is not None and str(updated).strip()
                else ""
            )
            ts_key = (title, workspace, status, ts_label)
            colliding_timestamps[ts_key] = colliding_timestamps.get(ts_key, 0) + 1

    lines: list[str] = []
    for index, (title, workspace, status, session) in enumerate(rows, 1):
        entry = f"{index}. **{title}** · {status}\n   {_inline_code(workspace)}"
        if counts[(title, workspace, status)] > 1:
            updated = session.get("updated_at")
            ts_label = (
                _format_timestamp(updated)
                if updated is not None and str(updated).strip()
                else ""
            )
            if ts_label and colliding_timestamps[(title, workspace, status, ts_label)] == 1:
                entry += f"\n   Updated: {ts_label}"
            elif ts_label:
                entry += f"\n   Updated: {ts_label} · ID: {_inline_code(str(session['id']))}"
            else:
                entry += f"\n   ID: {_inline_code(str(session['id']))}"
        lines.append(entry)
    return "\n\n".join(lines)


def _format_models(current_model: str, models: list[ModelInfo]) -> str:
    lines = [f"**Current model**\n{_inline_code(current_model)}", "\n**Available models**"]
    for model in models:
        display_name = model.display_name or "display name unavailable"
        efforts = ", ".join(_model_effort_choices(model))
        lines.append(f"- **{model.alias}** · {display_name}\n  Effort: {efforts}")
    return "\n".join(lines)


def _format_secondary_models(
    config: SecondaryModelConfig, models: list[ModelInfo]
) -> str:
    current = config.default_model or "primary model (inherited)"
    pool = dict(config.models or ())
    lines = [f"**Subagent default**\n{_inline_code(current)}", "Global · applies to future subagents."]
    if config.force:
        lines.append("Selection is forced to the default.")
    lines.append("\n**Available models**")
    for model in models:
        display_name = model.display_name or "display name unavailable"
        labels: list[str] = []
        if model.alias == config.default_model:
            labels.append("default")
        if model.alias in pool:
            labels.append("pool")
        marker = f" [{', '.join(labels)}]" if labels else ""
        description = pool.pop(model.alias, "")
        hint = f"\n  {description}" if description else ""
        lines.append(f"- **{model.alias}**{marker} · {display_name}{hint}")
    for alias, description in pool.items():
        marker = "default, pool" if alias == config.default_model else "pool"
        hint = f"\n  {description}" if description else ""
        lines.append(f"- **{alias}** [{marker}] · unavailable in catalog{hint}")
    return "\n".join(lines)


def _model_effort_choices(model: ModelInfo) -> tuple[str, ...]:
    efforts = tuple(dict.fromkeys(model.support_efforts))
    always_thinking = "always_thinking" in model.capabilities
    if efforts:
        return efforts if always_thinking else ("off", *efforts)
    if always_thinking:
        return ("on",)
    if _model_supports_thinking(model):
        return ("on", "off")
    return ("off",)


def _model_supports_thinking(model: ModelInfo) -> bool:
    return bool({"thinking", "always_thinking"}.intersection(model.capabilities))


def _find_model(models: list[ModelInfo], alias: str) -> ModelInfo:
    model = next((item for item in models if item.alias == alias), None)
    if model is None:
        raise KimiServerProtocolError(
            f"session model {alias!r} is absent from the model catalog"
        )
    return model


def _effective_model(
    profile: SessionProfile, status: SessionStatus, default_model: str
) -> str:
    return status.model or profile.model or default_model


def _format_status(
    profile: SessionProfile,
    status: SessionStatus,
    permission_mode: str,
    server_version: str,
    default_model: str,
    context: FileContext,
) -> str:
    state = "busy" if status.busy else "idle"
    lines = [
        f"{'●' if status.busy else '○'} **{profile.title}** · {state}",
        f"Model: {_effective_model(profile, status, default_model)}",
        f"Effort: {status.thinking_effort} · Plan: {'on' if status.plan_mode else 'off'} · Mode: {permission_mode}",
    ]
    if profile.pending_interaction != "none":
        lines.append(f"Pending: {profile.pending_interaction}")
    lines.extend(("", "› **Working folder**", _inline_code(context.cwd)))
    if context.environment_id != "local":
        lines.append(f"Target: {context.environment_id}")
        lines.append(f"Host workspace: {_inline_code(context.workspace.primary)}")
    elif context.workspace.primary != context.cwd:
        lines.append(f"Primary folder: {_inline_code(context.workspace.primary)}")
    lines.extend(("", f"Session ID: {_inline_code(profile.session_id)}", f"Kimi Code {server_version}"))
    return "\n".join(lines)


def _usage_bar(ratio: float) -> str:
    filled = min(10, max(0, round(ratio * 10)))
    return "[" + "█" * filled + "░" * (10 - filled) + "]"


def _format_usage(usage: SessionUsage) -> str:
    if usage.context_tokens is None or usage.context_limit is None:
        context = "unknown"
    elif usage.context_limit <= 0:
        context = f"{usage.context_tokens}/{usage.context_limit} (unknown percentage)"
    else:
        ratio = usage.context_tokens / usage.context_limit
        context = f"{_usage_bar(ratio)} {ratio * 100:.1f}% ({usage.context_tokens}/{usage.context_limit})"
    return "\n".join(
        (
            f"Input tokens: {_optional_number(usage.input_tokens)}",
            f"Output tokens: {_optional_number(usage.output_tokens)}",
            f"Cache-read tokens: {_optional_number(usage.cache_read_tokens)}",
            f"Cache-creation tokens: {_optional_number(usage.cache_creation_tokens)}",
            f"Context: {context}",
        )
    )


def _optional_number(value: int | None) -> str:
    return str(value) if value is not None else "unknown"


def _sort_tasks(tasks: list[TaskInfo]) -> list[TaskInfo]:
    return sorted(tasks, key=lambda task: _TASK_STATUS_DISPLAY[task.status][0])


def _format_tasks(tasks: list[TaskInfo], status: TaskStatus | None) -> str:
    if not tasks:
        suffix = f" with status {status}" if status is not None else ""
        return f"No tasks found{suffix}."
    heading = "Tasks" if status is None else f"{_task_status_label(status)} tasks"
    blocks = [f"**{heading} · {len(tasks)}**"]
    for index, task in enumerate(tasks, 1):
        _, icon, label = _TASK_STATUS_DISPLAY[task.status]
        blocks.append(
            "\n".join(
                (
                    f"{index}. {icon} **{label}** · {task.kind}",
                    _task_summary(task),
                )
            )
        )
    blocks.append("Use /tasks show <n> or /tasks cancel <n>.")
    return "\n\n".join(blocks)


def _format_task_detail(task: TaskInfo) -> str:
    _, icon, label = _TASK_STATUS_DISPLAY[task.status]
    lines = [f"{icon} **{label}** · {task.kind}"]
    if not _is_command_description(task):
        description = _one_line(task.description)
        if description:
            lines.extend(("", _truncate(description, TASK_DESCRIPTION_LIMIT)))
    if task.command is not None:
        command = _truncate(_one_line(task.command), TASK_COMMAND_LIMIT)
        lines.extend(("", "**Command**", _inline_code(command)))

    lines.extend(("", "**Timing**", _format_task_timing(task)))
    lines.extend(("", f"Task ID: {_inline_code(task.id)}"))

    output_heading = "**Output tail"
    if task.output_bytes is not None:
        output_heading += f" · {_format_bytes(task.output_bytes)}"
    output_heading += "**"
    if task.output_preview is None:
        output = "Output unavailable."
    elif not task.output_preview.strip():
        output = "No visible output."
    else:
        output = task.output_preview.rstrip()
    lines.extend(("", output_heading, output))
    return "\n".join(lines)


def _task_status_label(status: TaskStatus) -> str:
    return _TASK_STATUS_DISPLAY[status][2]


def _task_summary(task: TaskInfo) -> str:
    if _is_command_description(task):
        assert task.command is not None
        command = _truncate(_one_line(task.command), TASK_DESCRIPTION_LIMIT)
        return f"Command · {_inline_code(command)}"
    description = _one_line(task.description)
    if description:
        return _truncate(description, TASK_DESCRIPTION_LIMIT)
    if task.command is not None:
        command = _truncate(_one_line(task.command), TASK_DESCRIPTION_LIMIT)
        return f"Command · {_inline_code(command)}"
    return f"{task.kind.capitalize()} task"


def _is_command_description(task: TaskInfo) -> bool:
    if task.kind != "bash" or task.command is None:
        return False
    return _one_line(task.description).startswith("Bash:")


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _truncate(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _inline_code(value: str) -> str:
    return f"`{value.replace('`', 'ˋ')}`"


def _format_task_timing(task: TaskInfo) -> str:
    started = _parse_timestamp(task.started_at)
    completed = _parse_timestamp(task.completed_at)
    if started is not None and completed is not None and completed >= started:
        elapsed_ms = round((completed - started).total_seconds()) * 1000
        return (
            f"Ran {_format_milliseconds(elapsed_ms)} · "
            f"finished {_format_timestamp(completed)}"
        )
    if task.started_at is not None and task.completed_at is not None:
        return (
            f"Started {_format_timestamp(task.started_at)} · "
            f"finished {_format_timestamp(task.completed_at)}"
        )
    if task.started_at is not None:
        return f"Started {_format_timestamp(task.started_at)}"
    if task.completed_at is not None:
        return f"Finished {_format_timestamp(task.completed_at)}"
    return f"Created {_format_timestamp(task.created_at)}"


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _format_timestamp(value: Any) -> str:
    parsed = value if isinstance(value, datetime) else _parse_timestamp(value)
    if parsed is None:
        return str(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc)
        return parsed.strftime("%Y-%m-%d %H:%M:%S UTC")
    return parsed.strftime("%Y-%m-%d %H:%M:%S")


def _format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if amount < 1024 or unit == "GiB":
            return f"{amount:g} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    raise AssertionError("unreachable")


def _format_goal(goal: GoalInfo | None) -> str:
    if goal is None:
        return "No active goal."
    budget = goal.budget
    status_label = _GOAL_STATUS_LABELS.get(goal.status, goal.status.capitalize())
    lines = [f"› **Goal · {status_label}**", goal.objective]
    if goal.completion_criterion is not None:
        lines.extend(("", "**Done when**", goal.completion_criterion))
    lines.extend((
        "", "**Progress**",
        f"{goal.turns_used} turns · {goal.tokens_used} tokens · {_format_milliseconds(goal.wall_clock_ms)}",
        "", "**Budgets**",
    ))
    budgets = [
        _format_goal_budget_line(
            "Tokens",
            budget.token_budget,
            budget.remaining_tokens,
            budget.token_budget_reached,
        ),
        _format_goal_budget_line(
            "Turns",
            budget.turn_budget,
            budget.remaining_turns,
            budget.turn_budget_reached,
        ),
        _format_goal_budget_line(
            "Time",
            budget.wall_clock_budget_ms,
            budget.remaining_wall_clock_ms,
            budget.wall_clock_budget_reached,
            milliseconds=True,
        ),
    ]
    lines.extend([line for line in budgets if line] or ["No limits set."])
    if budget.over_budget:
        lines.append("**Budget exceeded.**")
    if goal.terminal_reason is not None:
        lines.extend(("", "**Outcome**", _humanize_identifier(goal.terminal_reason)))
    return "\n".join(lines)


def _format_goal_budget_line(
    label: str,
    limit: int | None,
    remaining: int | None,
    reached: bool,
    *,
    milliseconds: bool = False,
) -> str:
    if limit is None and remaining is None and not reached:
        return ""
    if milliseconds:
        limit_text = _format_milliseconds(limit) if limit is not None else "not set"
        remaining_text = (
            _format_milliseconds(remaining) if remaining is not None else "not set"
        )
    else:
        limit_text = str(limit) if limit is not None else "not set"
        remaining_text = str(remaining) if remaining is not None else "not set"
    return f"- {label}: {remaining_text} left / {limit_text}" + (" · limit reached" if reached else "")


def _format_milliseconds(value: int) -> str:
    if value < 1000:
        return f"{value} ms"
    seconds = value / 1000
    if seconds < 60:
        return f"{seconds:g} s"
    minutes, remaining_seconds = divmod(seconds, 60)
    if remaining_seconds:
        return f"{int(minutes)} min {remaining_seconds:g} s"
    return f"{int(minutes)} min"


def _format_skills(skills: list[SkillInfo]) -> str:
    if not skills:
        return "No skills available."
    return "\n\n".join(
        f"**{skill.name}** · {skill.source}\n{_truncate(_one_line(skill.description), 180)}" for skill in skills
    )


def _format_mcp_tools(tools: list[ToolInfo]) -> str:
    grouped: dict[str, list[ToolInfo]] = {}
    for tool in tools:
        if tool.source != "mcp" or not tool.mcp_server_id or not tool.active:
            continue
        grouped.setdefault(tool.mcp_server_id, []).append(tool)
    if not grouped:
        return "No MCP tools available for this session."
    sections: list[str] = []
    for server_id in sorted(grouped):
        lines = [f"**{server_id}**"]
        for tool in sorted(grouped[server_id], key=lambda item: item.name):
            description = f" — {_truncate(_one_line(tool.description), 180)}" if tool.description else ""
            lines.append(f"- **{tool.name}**{description}")
        sections.append("\n".join(lines))
    return "MCP servers:\n" + "\n\n".join(sections)


def _in_flight_assistant_text(
    snapshot: dict[str, Any], *, turn_id: int | None = None
) -> str | None:
    in_flight = snapshot.get("in_flight_turn")
    if not isinstance(in_flight, dict) or not _matches_snapshot_turn(
        in_flight, turn_id
    ):
        return None
    text = in_flight.get("assistant_text")
    return text if isinstance(text, str) else None


def _persisted_assistant_text(
    snapshot: dict[str, Any], *, prompt_id: str | None = None
) -> str | None:
    message = _persisted_assistant_message(snapshot, prompt_id=prompt_id)
    if message is None:
        return None
    content = message.get("content", [])
    parts = [
        part.get("text", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "text"
    ]
    return "".join(str(part) for part in parts)


def _in_flight_thinking_text(
    snapshot: dict[str, Any], *, turn_id: int | None = None
) -> str | None:
    in_flight = snapshot.get("in_flight_turn")
    if not isinstance(in_flight, dict) or not _matches_snapshot_turn(
        in_flight, turn_id
    ):
        return None
    text = in_flight.get("thinking_text")
    return text if isinstance(text, str) else None


def _persisted_thinking_text(
    snapshot: dict[str, Any], *, prompt_id: str | None = None
) -> str | None:
    message = _persisted_assistant_message(snapshot, prompt_id=prompt_id)
    if message is None:
        return None
    content = message.get("content", [])
    parts = [
        part.get("thinking", "")
        for part in content
        if isinstance(part, dict) and part.get("type") == "thinking"
    ]
    return "".join(str(part) for part in parts) if parts else None


def _snapshot_prompt_id(
    snapshot: dict[str, Any], *, turn_id: int | None = None
) -> str | None:
    in_flight = snapshot.get("in_flight_turn")
    if not isinstance(in_flight, dict) or not _matches_snapshot_turn(
        in_flight, turn_id
    ):
        return None
    prompt_id = in_flight.get("current_prompt_id")
    return prompt_id if isinstance(prompt_id, str) and prompt_id else None


def _matches_snapshot_turn(in_flight: dict[str, Any], turn_id: int | None) -> bool:
    if turn_id is None:
        return True
    snapshot_turn_id = in_flight.get("turn_id")
    return snapshot_turn_id is None or snapshot_turn_id == turn_id


def _persisted_assistant_message(
    snapshot: dict[str, Any], *, prompt_id: str | None
) -> dict[str, Any] | None:
    messages = snapshot.get("messages")
    items = messages.get("items", []) if isinstance(messages, dict) else []
    assistant_messages = [
        message
        for message in items
        if isinstance(message, dict) and message.get("role") == "assistant"
    ]
    if prompt_id is not None:
        for message in reversed(assistant_messages):
            if message.get("prompt_id") == prompt_id:
                return message
        if any(
            isinstance(message.get("prompt_id"), str)
            for message in assistant_messages
        ):
            return None
    if assistant_messages:
        return assistant_messages[-1]
    return None


def _format_history(
    snapshot: dict[str, Any],
    count: int,
    *,
    max_message_chars: int | None = HISTORY_MESSAGE_LIMIT,
) -> str | None:
    """Format the newest ``count`` snapshot messages for chat display.

    The snapshot is the server's authoritative post-undo/post-compaction
    view, so this reflects what the agent currently sees. Internal thinking
    and tool parts are skipped; non-text content parts become
    ``[attachment: <name>]`` placeholders.
    """

    messages = snapshot.get("messages")
    items = messages.get("items", []) if isinstance(messages, dict) else []
    entries = [item for item in items if isinstance(item, dict)]
    recent: list[str] = []
    for item in reversed(entries):
        body = _history_item_text(item, max_message_chars=max_message_chars)
        if body is None:
            continue
        role = item.get("role")
        label = role if isinstance(role, str) and role else "unknown"
        recent.append(f"[{label}]\n{body}")
        if len(recent) == count:
            break
    if not recent:
        return None
    recent.reverse()
    noun = "message" if len(recent) == 1 else "messages"
    return "\n\n".join([f"**Last {len(recent)} {noun}:**", *recent])


def _history_item_text(
    item: dict[str, Any], *, max_message_chars: int | None
) -> str | None:
    content = item.get("content")
    parts = content if isinstance(content, list) else []
    texts: list[str] = []
    attachments: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        part_type = part.get("type")
        if part_type == "text":
            text = part.get("text")
            if isinstance(text, str) and text:
                texts.append(text)
        elif part_type in {"thinking", "tool_use", "tool_result"}:
            continue
        else:
            attachments.append(f"[attachment: {_attachment_label(part)}]")
    body = "\n".join([*texts, *attachments]).strip()
    if not body:
        return None
    if max_message_chars is not None and len(body) > max_message_chars:
        body = body[:max_message_chars] + "…"
    return body
