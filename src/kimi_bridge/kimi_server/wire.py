"""Kimi wire-shape serialization and typed response parsing."""

from __future__ import annotations
from dataclasses import replace
from datetime import datetime, timezone

from typing import Any, cast

from ..interactions import (
    ApprovalRequest,
    MultipleChoiceAnswer,
    MultipleChoiceWithOtherAnswer,
    OtherAnswer,
    Question,
    QuestionAnswer,
    QuestionOption,
    QuestionRequest,
    SingleChoiceAnswer,
    SkippedAnswer,
)
from .types import (
    GoalBudget,
    GoalInfo,
    GoalStatus,
    InteractionEnd,
    InteractionUpdate,
    KimiServerProtocolError,
    ModelInfo,
    PendingInteractionKind,
    PermissionMode,
    QueuedPrompt,
    SecondaryModelConfig,
    SessionProfile,
    SessionStatus,
    SessionUsage,
    SkillInfo,
    SkillSource,
    TaskInfo,
    TaskKind,
    TaskStatus,
    ToolInfo,
    ToolSource,
)


_QUEUED_ATTACHMENT_TYPES: dict[str, str] = {
    "image": "image",
    "image_url": "image",
    "video": "video",
    "video_url": "video",
    "audio": "audio",
    "input_audio": "audio",
    "file": "file",
}


def _queued_prompt_from_wire(value: dict[str, Any]) -> QueuedPrompt:
    status = value["status"]
    if status not in {"running", "queued", "blocked", "failed"}:
        raise KimiServerProtocolError(f"unknown prompt status: {status!r}")
    parts = []
    for part in value["content"]:
        if part["type"] == "text":
            parts.append(part["text"])
        else:
            part_type = str(part["type"])
            label = part.get("name") or _QUEUED_ATTACHMENT_TYPES.get(
                part_type, part_type.replace("_", " ")
            )
            parts.append(f"[attachment: {label}]")
    return QueuedPrompt(str(value["prompt_id"]), status, "\n".join(parts))


def _model_info_from_wire(value: dict[str, Any]) -> ModelInfo:
    capabilities = value.get("capabilities") or []
    support_efforts = value.get("support_efforts") or []
    display_name = value.get("display_name")
    default_effort = value.get("default_effort")
    return ModelInfo(
        alias=str(value["model"]),
        provider=str(value["provider"]),
        display_name=(str(display_name) if display_name is not None else None),
        max_context_size=int(value["max_context_size"]),
        capabilities=tuple(str(item) for item in capabilities),
        support_efforts=tuple(str(item) for item in support_efforts),
        default_effort=(
            str(default_effort) if default_effort is not None else None
        ),
    )


def _secondary_model_config_from_wire(value: object) -> SecondaryModelConfig:
    if value is None:
        return SecondaryModelConfig(default_model=None, models=None, force=False)
    if not isinstance(value, dict):
        raise KimiServerProtocolError(
            "kimi server secondary_model configuration is not an object"
        )

    default_model = value.get("defaultModel")
    if default_model is None:
        default_model = value.get("default_model")
    if default_model is None:
        default_model = value.get("model")
    if default_model is not None and (
        not isinstance(default_model, str) or not default_model
    ):
        raise KimiServerProtocolError(
            "kimi server secondary_model configuration has an invalid default model"
        )

    raw_models = value.get("models")
    models: tuple[tuple[str, str], ...] | None = None
    if raw_models is not None:
        if not isinstance(raw_models, dict) or not all(
            isinstance(alias, str)
            and alias
            and isinstance(description, str)
            for alias, description in raw_models.items()
        ):
            raise KimiServerProtocolError(
                "kimi server secondary_model configuration has an invalid model pool"
            )
        models = tuple(raw_models.items())

    force = value.get("force", False)
    if not isinstance(force, bool):
        raise KimiServerProtocolError(
            "kimi server secondary_model configuration has an invalid force value"
        )
    return SecondaryModelConfig(
        default_model=default_model,
        models=models,
        force=force,
    )


def _session_usage_from_wire(
    value: dict[str, Any], *, live: dict[str, Any] | None = None
) -> SessionUsage:
    if live is not None:
        value = {**value, "context_tokens": live["context_tokens"]}
        if "max_context_tokens" in live:
            value["context_limit"] = live["max_context_tokens"]
    return SessionUsage(
        input_tokens=_optional_int(value.get("input_tokens")),
        output_tokens=_optional_int(value.get("output_tokens")),
        cache_read_tokens=_optional_int(value.get("cache_read_tokens")),
        cache_creation_tokens=_optional_int(value.get("cache_creation_tokens")),
        context_tokens=_optional_int(value.get("context_tokens")),
        context_limit=_optional_int(value.get("context_limit")),
    )


def _session_from_wire(value: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(value)
    metadata = value.get("metadata")
    cwd = value.get("cwd")
    if cwd is None and isinstance(metadata, dict):
        cwd = metadata.get("cwd")
    if cwd is not None:
        normalized["cwd"] = cwd
        normalized["metadata"] = {
            **(metadata if isinstance(metadata, dict) else {}),
            "cwd": cwd,
        }
    if "busy" not in normalized and "activity" in value:
        activity = value["activity"]
        if (
            not isinstance(activity, str)
            or activity not in {"idle", "turn", "background"}
        ):
            raise KimiServerProtocolError(f"unknown session activity: {activity!r}")
        normalized["busy"] = activity != "idle"
    return normalized


def session_recency_key(session: dict[str, Any]) -> tuple[int, float, str]:
    """Return a comparable newest-first sort key for one session payload.

    The Kimi contract types ``updated_at`` as an opaque value, so ISO
    timestamps in any offset and epoch numbers are parsed into comparable
    seconds instead of compared as strings; anything unparsed sorts below
    every parsed value by its original text.
    """
    value = session.get("updated_at")
    if isinstance(value, bool):
        return (0, 0.0, "")
    if isinstance(value, (int, float)):
        seconds = float(value)
        if abs(seconds) >= 1e12:
            # Epoch milliseconds.
            seconds /= 1000.0
        return (2, seconds, "")
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            return (1, 0.0, text)
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return (2, moment.timestamp(), "")
    return (0, 0.0, "")


def _session_workspace_from_wire(value: dict[str, Any]) -> str:
    workspace = _session_from_wire(value).get("cwd")
    if not isinstance(workspace, str) or not workspace:
        raise KimiServerProtocolError("session object has no working directory")
    return workspace


def _session_busy_from_wire(value: dict[str, Any]) -> bool:
    normalized = _session_from_wire(value)
    if "busy" not in normalized:
        raise KimiServerProtocolError("session object has no activity state")
    return bool(normalized["busy"])


def _session_profile_from_wire(
    value: dict[str, Any],
    *,
    agent: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
) -> SessionProfile:
    agent_config = value.get("agent_config") or agent
    if not isinstance(agent_config, dict):
        raise KimiServerProtocolError("session object has no effective agent config")
    model = agent_config.get("model")
    if not model:
        raise KimiServerProtocolError("session profile has no configured model")
    pending_interaction = value.get("pending_interaction", "none")
    if pending_interaction not in {"none", "approval", "question"}:
        raise KimiServerProtocolError(
            f"unknown pending interaction kind: {pending_interaction!r}"
        )
    permission_mode = agent_config.get("permission_mode")
    if permission_mode is not None and permission_mode not in {
        "manual",
        "auto",
        "yolo",
    }:
        raise KimiServerProtocolError(
            f"unknown session permission mode: {permission_mode!r}"
        )
    thinking_effort = agent_config.get("thinking")
    plan_mode = agent_config.get("plan_mode")
    return SessionProfile(
        session_id=str(value["id"]),
        title=str(value["title"]),
        workspace=_session_workspace_from_wire(value),
        busy=_session_busy_from_wire(value),
        pending_interaction=cast(PendingInteractionKind, pending_interaction),
        model=str(model),
        thinking_effort=(
            str(thinking_effort) if thinking_effort is not None else None
        ),
        permission_mode=cast(PermissionMode | None, permission_mode),
        plan_mode=(bool(plan_mode) if plan_mode is not None else None),
        usage=_session_usage_from_wire(value.get("usage") or {}, live=usage),
    )


def _session_status_from_wire(
    value: dict[str, Any],
    *,
    agent: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
) -> SessionStatus:
    agent_config = value.get("agent_config")
    if agent_config is None:
        agent_config = {}
    if not isinstance(agent_config, dict):
        raise KimiServerProtocolError("session agent_config is not an object")
    if agent is not None:
        agent_config = {
            **agent_config,
            **{
                name: agent[name]
                for name in (
                    "model",
                    "thinking",
                    "permission_mode",
                    "plan_mode",
                    "swarm_mode",
                )
                if name in agent
            },
        }
    permission_mode = agent_config.get("permission_mode")
    if permission_mode is not None and permission_mode not in {
        "manual",
        "auto",
        "yolo",
    }:
        raise KimiServerProtocolError(
            f"unknown session permission mode: {permission_mode!r}"
        )
    model = agent_config.get("model")
    thinking = agent_config.get("thinking")
    context = _session_usage_from_wire(value.get("usage") or {}, live=usage)
    context_tokens = context.context_tokens
    if context_tokens is None:
        context_tokens = 0
    return SessionStatus(
        busy=_session_busy_from_wire(value),
        model=str(model) if model else None,
        thinking_effort=str(thinking) if thinking else "",
        permission_mode=cast(PermissionMode, permission_mode),
        plan_mode=bool(agent_config.get("plan_mode", False)),
        swarm_mode=bool(agent_config.get("swarm_mode", False)),
        context_tokens=int(context_tokens),
        context_limit=context.context_limit,
    )


def _goal_info_from_wire(value: dict[str, Any]) -> GoalInfo:
    status = value["status"]
    if status not in {"active", "paused", "blocked", "complete"}:
        raise KimiServerProtocolError(f"unknown goal status: {status!r}")
    budget = value.get("budget") or {}
    completion_criterion = value.get(
        "completionCriterion", value.get("completion_criterion")
    )
    terminal_reason = value.get("terminalReason", value.get("terminal_reason"))
    return GoalInfo(
        id=str(value.get("goalId", value.get("goal_id", ""))),
        objective=str(value["objective"]),
        completion_criterion=(
            str(completion_criterion)
            if completion_criterion is not None
            else None
        ),
        status=cast(GoalStatus, status),
        turns_used=int(value.get("turnsUsed", value.get("turns_used", 0))),
        tokens_used=int(value.get("tokensUsed", value.get("tokens_used", 0))),
        wall_clock_ms=int(value.get("wallClockMs", value.get("wall_clock_ms", 0))),
        budget=GoalBudget(
            token_budget=_optional_int(budget.get("tokenBudget")),
            turn_budget=_optional_int(budget.get("turnBudget")),
            wall_clock_budget_ms=_optional_int(
                budget.get("wallClockBudgetMs")
            ),
            remaining_tokens=_optional_int(budget.get("remainingTokens")),
            remaining_turns=_optional_int(budget.get("remainingTurns")),
            remaining_wall_clock_ms=_optional_int(
                budget.get("remainingWallClockMs")
            ),
            token_budget_reached=bool(budget.get("tokenBudgetReached", False)),
            turn_budget_reached=bool(budget.get("turnBudgetReached", False)),
            wall_clock_budget_reached=bool(
                budget.get("wallClockBudgetReached", False)
            ),
            over_budget=bool(budget.get("overBudget", False)),
        ),
        terminal_reason=(
            str(terminal_reason) if terminal_reason is not None else None
        ),
    )


_TASK_KINDS = {"shell": "bash", "subagent": "subagent", "other": "tool"}
_TASK_OUTCOMES = {
    "completed": "completed",
    "failed": "failed",
    "timed_out": "failed",
    "lost": "failed",
    "killed": "cancelled",
}


def _task_info_from_wire(
    value: dict[str, Any], *, session_id: str, owner_agent_id: str = "main"
) -> TaskInfo:
    kind = value.get("kind")
    status = value.get("status")
    if kind not in _TASK_KINDS:
        raise KimiServerProtocolError(f"unknown task kind: {kind!r}")
    if status not in {"running", "ended"}:
        raise KimiServerProtocolError(f"unknown task status: {status!r}")
    mapped_status: str = "running"
    if status == "ended":
        outcome = value.get("outcome")
        if outcome not in _TASK_OUTCOMES:
            raise KimiServerProtocolError(f"unknown task outcome: {outcome!r}")
        mapped_status = _TASK_OUTCOMES[outcome]
    command = value.get("command")
    result_summary = value.get("result_summary")
    error = value.get("error")
    preview = (
        str(result_summary)
        if result_summary
        else (str(error) if error else None)
    )
    return TaskInfo(
        id=str(value["task_id"]),
        session_id=session_id,
        kind=cast(TaskKind, _TASK_KINDS[kind]),
        description=str(value.get("description") or ""),
        status=cast(TaskStatus, mapped_status),
        command=str(command) if command is not None else None,
        created_at=value.get("started_at"),
        started_at=value.get("started_at"),
        completed_at=value.get("ended_at"),
        output_preview=preview,
        output_bytes=None,
        owner_agent_id=owner_agent_id,
        child_agent_id=value.get("child_agent_id"),
        detached=bool(value.get("detached", True)),
        swarm_index=value.get("swarm_index"),
        phase=value.get("phase"),
        model=value.get("model"),
    )


def _skill_info_from_wire(value: dict[str, Any]) -> SkillInfo:
    source = value["source"]
    if source not in {"project", "user", "extra", "builtin"}:
        raise KimiServerProtocolError(f"unknown skill source: {source!r}")
    skill_type = value.get("type")
    disable_model_invocation = value.get("disable_model_invocation")
    return SkillInfo(
        name=str(value["name"]),
        description=str(value["description"]),
        source=cast(SkillSource, source),
        path=str(value["path"]),
        kind=str(skill_type) if skill_type is not None else None,
        disable_model_invocation=(
            bool(disable_model_invocation)
            if disable_model_invocation is not None
            else None
        ),
    )


def _tool_info_from_wire(value: dict[str, Any]) -> ToolInfo:
    source = value["source"]
    if source not in {"builtin", "skill", "mcp"}:
        raise KimiServerProtocolError(f"unknown tool source: {source!r}")
    mcp_server_id = value.get("mcp_server_id")
    return ToolInfo(
        name=str(value["name"]),
        description=str(value["description"]),
        source=cast(ToolSource, source),
        mcp_server_id=(
            str(mcp_server_id) if mcp_server_id is not None else None
        ),
        active=bool(value.get("active", True)),
    )


def _optional_int(value: Any) -> int | None:
    return int(value) if value is not None else None


def _interaction_update_from_wire(value: dict[str, Any]) -> InteractionUpdate:
    session_id = str(value["session_id"])
    interaction_id = str(value["interaction_id"])
    kind = value["kind"]
    if kind not in {"approval", "question"}:
        raise KimiServerProtocolError(f"unknown interaction kind: {kind!r}")
    if value["status"] == "ended":
        outcome = value["outcome"]
        allowed = (
            {"approved", "rejected", "cancelled"}
            if kind == "approval"
            else {"answered", "dismissed", "cancelled"}
        )
        if outcome not in allowed:
            raise KimiServerProtocolError(f"invalid interaction outcome: {outcome!r}")
        return InteractionUpdate(
            session_id, interaction_id, None, cast(InteractionEnd, outcome)
        )
    if value["status"] != "pending":
        raise KimiServerProtocolError(
            f"unknown interaction status: {value['status']!r}"
        )
    parser = (
        _approval_request_from_wire
        if kind == "approval"
        else _question_request_from_wire
    )
    request = parser(value["request"], interaction_id=interaction_id, session_id=session_id)
    if isinstance(request, ApprovalRequest):
        request = replace(request, agent_id=value["agent_id"], tool_call_id=value.get("tool_call_id"))
    return InteractionUpdate(
        session_id,
        interaction_id,
        request,
    )


def _approval_request_from_wire(
    value: dict[str, Any], *, interaction_id: str, session_id: str
) -> ApprovalRequest:
    action = value.get("action")
    return ApprovalRequest(
        id=interaction_id,
        session_id=session_id,
        tool_name=str(value["tool_name"]),
        action=str(action) if action else "Approval required",
        input_display=value.get("tool_input_display"),
    )


def _question_request_from_wire(
    value: dict[str, Any], *, interaction_id: str, session_id: str
) -> QuestionRequest:
    questions: list[Question] = []
    for item in value["questions"]:
        options = tuple(
            QuestionOption(
                id=str(option["id"]),
                label=str(option["label"]),
                description=(
                    str(option["description"])
                    if option.get("description") is not None
                    else None
                ),
            )
            for option in item["options"]
        )
        questions.append(
            Question(
                id=str(item["id"]),
                text=str(item["question"]),
                options=options,
                header=(str(item["header"]) if item.get("header") else None),
                body=str(item["body"]) if item.get("body") else None,
                multi_select=bool(item.get("multi_select", False)),
                allow_other=bool(item.get("allow_other", False)),
                other_label=(
                    str(item["other_label"]) if item.get("other_label") else None
                ),
            )
        )
    return QuestionRequest(
        id=interaction_id,
        session_id=session_id,
        questions=tuple(questions),
    )


def _question_answer_to_wire(answer: QuestionAnswer) -> dict[str, Any]:
    if isinstance(answer, SkippedAnswer):
        return {"kind": "skipped"}
    if isinstance(answer, SingleChoiceAnswer):
        return {"kind": "single", "option_id": answer.option_id}
    if isinstance(answer, MultipleChoiceAnswer):
        return {"kind": "multi", "option_ids": list(answer.option_ids)}
    if isinstance(answer, OtherAnswer):
        return {"kind": "other", "text": answer.text}
    if isinstance(answer, MultipleChoiceWithOtherAnswer):
        return {
            "kind": "multi_with_other",
            "option_ids": list(answer.option_ids),
            "other_text": answer.text,
        }
    raise TypeError(f"unsupported question answer: {type(answer).__name__}")
