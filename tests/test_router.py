from __future__ import annotations

import asyncio
import os
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from kimi_bridge import __main__ as main_module
from kimi_bridge.interactions import (
    ApprovalPrompt,
    ApprovalRequest,
    ApprovalResponse,
    InteractionOutcome,
    InteractionPrompt,
    MultipleChoiceAnswer,
    MultipleChoiceWithOtherAnswer,
    OtherAnswer,
    Question,
    QuestionAnswer,
    QuestionOption,
    QuestionPrompt,
    QuestionRequest,
    QuestionResponse,
    SingleChoiceAnswer,
    SkippedAnswer,
)
from kimi_bridge.kimi_server import (
    GoalBudget,
    GoalInfo,
    GoalActivity,
    SessionActivity,
    AgentActivity,
    GoalStatus,
    InteractionResolution,
    InteractionUpdate,
    InteractionSnapshot,
    KimiServerAPIError,
    AccountQuota,
    FileContext,
    WorkspaceInfo,
    PlanDocument,
    KimiServerError,
    KimiServerOperationError,
    KimiServerProtocolError,
    KimiServerTransportError,
    ModelInfo,
    PromptContent,
    PromptDelivery,
    PromptOutcome,
    PromptQueue,
    PromptSteeringError,
    PromptSubmission,
    PromptSubmissionUncertain,
    SecondaryModelConfig,
    SessionArchiveUncertain,
    PromptMedia,
    SessionProfile,
    SessionStatus,
    SessionUsage,
    SkillInfo,
    TaskInfo,
    TaskStatus,
    ToolInfo,
)
from kimi_bridge.platforms.base import (
    ActorRef,
    ConversationRef,
    InboundAudio,
    InboundFile,
    InboundHandler,
    InboundImage,
    InboundInteraction,
    InboundMessage,
    InboundVideo,
    MessageRef,
    OutboundFile,
)
from kimi_bridge.router import ChatRouter
from kimi_bridge.router.core import (
    VOICE_TRANSCRIPT_PREFIX,
    VOICE_UNTRANSCRIBED_NOTICE,
)
from kimi_bridge.router.help import COMMAND_HELP, command_help_details
from kimi_bridge.state import (
    BridgeState,
    ConversationBinding,
    DeliveryRoute,
    StateStore,
)


class FakeKimiClient:
    def __init__(self) -> None:
        self.server_version = "0.28.1"
        self.server_version_checks = 0
        self.default_model = "kimi-code/k3"
        self.secondary_model = SecondaryModelConfig(None, None, False)
        self.secondary_model_updates: list[str] = []
        self.secondary_model_entry_updates: list[tuple[str, str]] = []
        self.reloads: list[str] = []
        self.reload_error: KimiServerAPIError | None = None
        self.created: list[tuple[str, str | None, dict[str, Any]]] = []
        self.prompts: list[tuple[str, str | PromptContent, dict[str, Any]]] = []
        self.prompt_outcomes: list[PromptOutcome] = []
        self.prompt_deliveries: list[PromptDelivery] = []
        self.prompt_error: KimiServerError | None = None
        self.creation_error: KimiServerError | None = None
        self.interaction_resolution = InteractionResolution.APPLIED
        self.interaction_error: KimiServerError | None = None
        self.profile_updates: list[tuple[str, dict[str, Any]]] = []
        self.compact_calls: list[tuple[str, str | None]] = []
        self.compact_error: KimiServerAPIError | None = None
        self.undo_calls: list[tuple[str, int]] = []
        self.undo_error: KimiServerAPIError | None = None
        self.goals: dict[str, GoalInfo] = {}
        self.native_uploads: set[str] = set()
        self.plan_documents: dict[str, PlanDocument] = {}
        self.goal_subscription_ready: list[bool] = []
        self.models = [
            ModelInfo(
                alias="kimi-code/k3",
                provider="kimi-code",
                display_name="K3",
                max_context_size=262_144,
                capabilities=(
                    "thinking",
                    "always_thinking",
                    "image_in",
                    "video_in",
                ),
                support_efforts=("low", "high", "max"),
                default_effort="high",
            )
        ]
        self.session_model = self.models[0]
        self.tasks: dict[str, list[TaskInfo]] = {}
        self.task_details: dict[tuple[str, str], TaskInfo] = {}
        self.task_list_calls: list[tuple[str, TaskStatus | None]] = []
        self.task_detail_calls: list[tuple[str, str, int]] = []
        self.cancelled_tasks: list[tuple[str, str]] = []
        self.skills: dict[str, list[SkillInfo]] = {}
        self.activated_skills: list[tuple[str, str, str]] = []
        self.activation_subscription_ready: list[bool] = []
        self.tools: dict[str, list[ToolInfo]] = {}
        self.aborted: list[str] = []
        self.abort_result = True
        self.stopped: list[str] = []
        self.archived: list[str] = []
        self.archive_error: KimiServerError | None = None
        self.stop_result = True
        self.sessions: list[dict[str, Any]] = []
        self.create_model_persists = True
        self.model_updates_persist = True
        self.status_models: dict[str, str | None] = {}
        self.status_permission_modes: dict[str, str | None] = {}
        self.prompt_queues: dict[str, PromptQueue] = {}
        self.cancelled_prompts: list[tuple[str, str]] = []
        self.steered_prompts: list[tuple[str, str]] = []
        self.goal_edits: list[tuple[str, str]] = []
        self.restored: list[str] = []
        self.forks: list[str] = []
        self.restore_error: KimiServerError | None = None
        self.list_calls: list[dict[str, Any]] = []
        self.list_page_size = 50
        self.subscriptions: list[str] = []
        self.stream_actions: list[tuple[str, str]] = []
        self.call_order: list[str] = []
        self.snapshots: dict[str, dict[str, Any]] = {}
        self.snapshot_sequences: dict[str, list[dict[str, Any]]] = {}
        self.snapshot_calls: list[str] = []
        self.approvals: dict[str, list[ApprovalRequest]] = {}
        self.questions: dict[str, list[QuestionRequest]] = {}
        self.resolved_approvals: list[tuple[str, str, str]] = []
        self.resolved_questions: list[
            tuple[str, str, tuple[QuestionAnswer, ...]]
        ] = []
        self.dismissed_questions: list[tuple[str, str]] = []
        self.stream_errors: dict[str, BaseException] = {}
        self._events: dict[
            str, asyncio.Queue[dict[str, Any] | BaseException]
        ] = {}
        self._ready: dict[str, asyncio.Event] = {}

    async def create_session(
        self,
        workspace: str,
        *,
        title: str | None = None,
        **profile: Any,
    ) -> str:
        if self.creation_error is not None:
            raise self.creation_error
        session_id = f"session-{len(self.created) + 1}"
        self.created.append((workspace, title, profile))
        self.sessions.insert(
            0,
            {
                "id": session_id,
                "title": title or "",
                "busy": False,
                "metadata": {"cwd": workspace},
                "agent_config": profile,
            },
        )
        if not self.create_model_persists:
            self.status_models[session_id] = None
        return session_id

    async def submit_prompt(
        self,
        session_id: str,
        content: str | PromptContent,
        *,
        delivery: PromptDelivery = PromptDelivery.ENQUEUE,
        **profile: Any,
    ) -> PromptSubmission:
        self.call_order.append("submit")
        self.prompts.append((session_id, content, profile))
        self.prompt_deliveries.append(delivery)
        if self.prompt_error is not None:
            raise self.prompt_error
        outcome = self.prompt_outcomes.pop(0) if self.prompt_outcomes else PromptOutcome.SUBMITTED
        return PromptSubmission(f"prompt-{len(self.prompts)}", outcome)

    async def get_session_model(self, session_id: str) -> ModelInfo:
        return self.session_model

    async def get_server_version(self) -> str:
        return self.server_version

    async def check_server_version(self) -> str:
        self.server_version_checks += 1
        return self.server_version

    async def get_default_model(self) -> str:
        return self.default_model

    async def get_secondary_model(self) -> SecondaryModelConfig:
        return self.secondary_model

    async def set_secondary_model(self, model: str) -> SecondaryModelConfig:
        self.secondary_model_updates.append(model)
        models = self.secondary_model.models
        if models is not None and model not in dict(models):
            models = (*models, (model, ""))
        self.secondary_model = SecondaryModelConfig(
            default_model=model,
            models=models,
            force=self.secondary_model.force,
        )
        return self.secondary_model

    async def set_secondary_model_entry(
        self, model: str, description: str
    ) -> SecondaryModelConfig:
        self.secondary_model_entry_updates.append((model, description))
        return self.secondary_model

    async def reload_session(self, session_id: str) -> None:
        self.reloads.append(session_id)
        if self.reload_error is not None:
            raise self.reload_error

    async def list_models(self) -> list[ModelInfo]:
        return list(self.models)

    async def archive_session(self, session_id: str) -> None:
        self.archived.append(session_id)
        if self.archive_error is not None:
            raise self.archive_error

    async def is_session_archived(self, session_id: str) -> bool:
        return (await self.get_session(session_id)).get("archived", False)

    async def get_session_profile(self, session_id: str) -> SessionProfile:
        session = await self.get_session(session_id)
        agent_config = session.setdefault("agent_config", {})
        return SessionProfile(
            session_id=session_id,
            title=str(session.get("title", "")),
            workspace=str(session["metadata"]["cwd"]),
            busy=bool(session.get("busy", False)),
            pending_interaction=session.get("pending_interaction", "none"),
            model=str(agent_config.get("model", "kimi-code/k3")),
            thinking_effort=agent_config.get("thinking", "high"),
            permission_mode=agent_config.get("permission_mode", "manual"),
            plan_mode=bool(agent_config.get("plan_mode", False)),
            usage=session.get(
                "usage",
                SessionUsage(0, 0, 0, 0, 0, 262_144),
            ),
        )

    async def get_session_status(self, session_id: str) -> SessionStatus:
        profile = await self.get_session_profile(session_id)
        context_tokens = profile.usage.context_tokens or 0
        context_limit = profile.usage.context_limit or 0
        return SessionStatus(
            busy=profile.busy,
            model=(
                self.status_models[session_id]
                if session_id in self.status_models
                else profile.model
            ),
            thinking_effort=profile.thinking_effort or "off",
            permission_mode=(
                self.status_permission_modes[session_id]
                if session_id in self.status_permission_modes
                else (profile.permission_mode or "manual")
            ),
            plan_mode=bool(profile.plan_mode),
            swarm_mode=bool((await self.get_session(session_id)).get("agent_config", {}).get("swarm_mode", False)),
            context_tokens=context_tokens,
            context_limit=context_limit,
        )

    async def inspect_activity(self, session_id: str) -> SessionActivity:
        goal = await self.get_goal(session_id)
        return SessionActivity(
            session_id,
            (AgentActivity("main", "idle"),),
            tuple(self.tasks.get(session_id, ())),
            GoalActivity(goal.objective, goal.status) if goal is not None else None,
        )

    async def get_inbox_workspace(self, session_id: str) -> Path | None:
        if session_id in self.native_uploads:
            return None
        return Path((await self.get_file_context(session_id)).cwd)

    async def get_file_context(self, session_id: str) -> FileContext:
        cwd = (await self.get_session(session_id))["metadata"]["cwd"]
        return FileContext(WorkspaceInfo("workspace:" + cwd, cwd, ()), cwd)

    async def get_plan_document(self, request: ApprovalRequest) -> PlanDocument | None:
        return self.plan_documents.get(request.id)

    async def get_account_quota(self) -> AccountQuota:
        return AccountQuota(False)

    async def get_session_usage(self, session_id: str) -> SessionUsage:
        return (await self.get_session_profile(session_id)).usage

    async def inspect_session(self, session_id: str) -> SessionStatus:
        return await self.get_session_status(session_id)

    async def get_prompt_queue(self, session_id: str) -> PromptQueue:
        return self.prompt_queues.get(session_id, PromptQueue(None, ()))

    async def cancel_prompt(self, session_id: str, prompt_id: str) -> bool:
        self.cancelled_prompts.append((session_id, prompt_id))
        return True

    async def steer_prompt(self, session_id: str, prompt_id: str) -> None:
        self.steered_prompts.append((session_id, prompt_id))

    async def edit_goal(self, session_id: str, objective: str) -> GoalInfo:
        self.goal_edits.append((session_id, objective))
        self.goals[session_id] = replace(self.goals[session_id], objective=objective)
        return self.goals[session_id]

    async def fork_session(self, session_id: str) -> str:
        from copy import deepcopy
        self.forks.append(session_id)
        session = deepcopy(await self.get_session(session_id))
        session["id"] = "forked-session"
        session["busy"] = False
        self.sessions.append(session)
        return session["id"]

    async def restore_session(self, session_id: str) -> str:
        self.restored.append(session_id)
        if self.restore_error is not None:
            raise self.restore_error
        session = await self.get_session(session_id)
        session["archived"] = False
        return session_id

    async def compact_session(
        self, session_id: str, *, instruction: str | None = None,
    ) -> None:
        self.compact_calls.append((session_id, instruction))
        if self.compact_error is not None:
            raise self.compact_error

    async def undo_session(self, session_id: str, *, count: int = 1) -> None:
        self.undo_calls.append((session_id, count))
        if self.undo_error is not None:
            raise self.undo_error

    async def get_goal(self, session_id: str) -> GoalInfo | None:
        return self.goals.get(session_id)

    async def update_profile(
        self,
        session_id: str,
        *,
        title: str | None = None,
        model: str | None = None,
        thinking: str | None = None,
        permission_mode: str | None = None,
        plan_mode: bool | None = None,
        swarm_mode: bool | None = None,
        goal_objective: str | None = None,
        goal_control: str | None = None,
    ) -> SessionProfile:
        changes = {
            key: value
            for key, value in {
                "title": title,
                "model": model,
                "thinking": thinking,
                "permission_mode": permission_mode,
                "plan_mode": plan_mode,
                "swarm_mode": swarm_mode,
                "goal_objective": goal_objective,
                "goal_control": goal_control,
            }.items()
            if value is not None
        }
        self.profile_updates.append((session_id, changes))
        session = await self.get_session(session_id)
        if title is not None:
            session["title"] = title
        agent_config = session.setdefault("agent_config", {})
        agent_config.update(
            {
                key: value
                for key, value in changes.items()
                if key != "title"
            }
        )
        if model is not None and self.model_updates_persist:
            self.status_models[session_id] = model
        if goal_objective is not None:
            ready = self._ready.get(session_id)
            self.goal_subscription_ready.append(
                ready is not None and ready.is_set()
            )
            self.call_order.append("goal:create")
            self.goals[session_id] = _goal(objective=goal_objective)
        if goal_control is not None:
            if goal_control == "resume":
                ready = self._ready.get(session_id)
                self.goal_subscription_ready.append(
                    ready is not None and ready.is_set()
                )
            self.call_order.append(f"goal:{goal_control}")
            goal = self.goals.get(session_id)
            if goal_control == "cancel":
                self.goals.pop(session_id, None)
            elif goal is not None:
                next_status = "paused" if goal_control == "pause" else "active"
                self.goals[session_id] = replace(goal, status=next_status)
            if goal_control in {"pause", "cancel"}:
                session["busy"] = False
            elif goal_control == "resume":
                session["busy"] = True
        return await self.get_session_profile(session_id)

    async def list_tasks(
        self, session_id: str, *, status: TaskStatus | None = None
    ) -> list[TaskInfo]:
        self.task_list_calls.append((session_id, status))
        tasks = self.tasks.get(session_id, [])
        return [task for task in tasks if status is None or task.status == status]

    async def get_task(
        self, session_id: str, task_id: str, *, output_bytes: int = 8192
    ) -> TaskInfo:
        self.task_detail_calls.append((session_id, task_id, output_bytes))
        return self.task_details[(session_id, task_id)]

    async def cancel_task(self, session_id: str, task_id: str) -> bool:
        self.cancelled_tasks.append((session_id, task_id))
        return True

    async def list_skills(self, session_id: str) -> list[SkillInfo]:
        return list(self.skills.get(session_id, []))

    async def activate_skill(
        self, session_id: str, skill_name: str, *, args: str = ""
    ) -> str:
        ready = self._ready.get(session_id)
        self.activation_subscription_ready.append(
            ready is not None and ready.is_set()
        )
        self.activated_skills.append((session_id, skill_name, args))
        return skill_name

    async def list_tools(self, session_id: str) -> list[ToolInfo]:
        return list(self.tools.get(session_id, []))

    async def list_sessions(self, **params: Any) -> list[dict[str, Any]]:
        self.list_calls.append(params)
        sessions = [
            session
            for session in self.sessions
            if bool(session.get("busy")) is params["busy"]
        ]
        if params.get("archived_only"):
            sessions = [session for session in sessions if session.get("archived")]
        elif not params.get("include_archive"):
            sessions = [session for session in sessions if not session.get("archived")]
        ids = [str(session["id"]) for session in sessions]
        # The list is newest-first: after_id selects newer records,
        # before_id selects older ones.
        after_id = params.get("after_id")
        if after_id is not None:
            sessions = sessions[: ids.index(after_id)] if after_id in ids else []
        before_id = params.get("before_id")
        if before_id is not None:
            sessions = (
                sessions[ids.index(before_id) + 1 :] if before_id in ids else []
            )
        return sessions[: params.get("page_size")]

    async def list_all_sessions(self, **params: Any) -> list[dict[str, Any]]:
        page_size = params.get("page_size") or self.list_page_size
        sessions: list[dict[str, Any]] = []
        before_id: str | None = None
        while True:
            page = await self.list_sessions(
                busy=params["busy"], page_size=page_size, before_id=before_id
            )
            if not page:
                break
            sessions.extend(page)
            last_id = str(page[-1]["id"])
            if len(page) < page_size or last_id == before_id:
                break
            before_id = last_id
        return sessions

    async def find_session(self, session_id: str) -> dict[str, Any] | None:
        return next((item for item in self.sessions if item["id"] == session_id), None)

    async def get_session(self, session_id: str) -> dict[str, Any]:
        session = next(
            (item for item in self.sessions if item["id"] == session_id), None
        )
        if session is None:
            raise KimiServerAPIError(40401, f"session not found: {session_id}")
        return session

    async def abort_prompt(self, session_id: str) -> bool:
        self.call_order.append(f"abort:{session_id}")
        self.aborted.append(session_id)
        session = next(
            (item for item in self.sessions if item["id"] == session_id), None
        )
        if session is not None:
            session["busy"] = False
        return self.abort_result

    async def abort_session(self, session_id: str) -> bool:
        self.call_order.append(f"stop:{session_id}")
        self.stopped.append(session_id)
        session = next(
            (item for item in self.sessions if item["id"] == session_id), None
        )
        if session is not None:
            session["busy"] = False
        return self.stop_result

    async def get_snapshot(self, session_id: str) -> dict[str, Any]:
        self.snapshot_calls.append(session_id)
        sequence = self.snapshot_sequences.get(session_id)
        if sequence:
            return sequence.pop(0)
        return self.snapshots.get(
            session_id,
            {"in_flight_turn": None, "messages": {"items": []}},
        )

    async def resolve_approval(
        self, session_id: str, approval_id: str, decision: str
    ) -> InteractionResolution:
        if self.interaction_error is not None:
            raise self.interaction_error
        self.resolved_approvals.append((session_id, approval_id, decision))
        self.approvals[session_id] = [
            item
            for item in self.approvals.get(session_id, [])
            if item.id != approval_id
        ]
        return self.interaction_resolution

    async def resolve_question(
        self,
        session_id: str,
        question_id: str,
        answers: tuple[QuestionAnswer, ...],
    ) -> InteractionResolution:
        if self.interaction_error is not None:
            raise self.interaction_error
        self.resolved_questions.append((session_id, question_id, answers))
        self.questions[session_id] = [
            item
            for item in self.questions.get(session_id, [])
            if item.id != question_id
        ]
        return self.interaction_resolution

    async def dismiss_question(self, session_id: str, question_id: str) -> InteractionResolution:
        if self.interaction_error is not None:
            raise self.interaction_error
        self.dismissed_questions.append((session_id, question_id))
        self.questions[session_id] = [
            item
            for item in self.questions.get(session_id, [])
            if item.id != question_id
        ]
        return self.interaction_resolution

    async def wait_until_subscribed(
        self, session_id: str, *, timeout: float = 1
    ) -> None:
        ready = self._ready.setdefault(session_id, asyncio.Event())
        await asyncio.wait_for(ready.wait(), timeout)

    async def subscribe_events(self, session_id: str, *, include_activity: bool = False):
        self.subscriptions.append(session_id)
        self.stream_actions.append(("subscribe", session_id))
        error = self.stream_errors.get(session_id)
        if error is not None:
            raise error
        queue = self._events.setdefault(session_id, asyncio.Queue())
        self._ready.setdefault(session_id, asyncio.Event()).set()
        requests = [
            *self.approvals.get(session_id, []),
            *self.questions.get(session_id, []),
        ]
        yield InteractionSnapshot(
            session_id, frozenset(request.id for request in requests)
        )
        for request in requests:
            yield InteractionUpdate(session_id, request.id, request)
        while True:
            item = await queue.get()
            if isinstance(item, BaseException):
                raise item
            yield item

    def emit(self, session_id: str, event: dict[str, Any]) -> None:
        self._events.setdefault(session_id, asyncio.Queue()).put_nowait(event)

    def fail_stream(self, session_id: str, error: BaseException) -> None:
        self._events.setdefault(session_id, asyncio.Queue()).put_nowait(error)


class FakeAdapter:
    name = "feishu"

    def __init__(
        self,
        *,
        message_limit: int | None = 1000,
        supports_edits: bool = True,
        supports_interactions: bool = True,
        message_edit_limit: int | None = 20,
    ) -> None:
        self.message_limit = message_limit
        self.supports_edits = supports_edits
        self.supports_interactions = supports_interactions
        self.message_edit_limit = message_edit_limit
        self.sent: list[tuple[MessageRef, ConversationRef, str]] = []
        self.notice_texts: list[tuple[MessageRef, ConversationRef, str]] = []
        self.final_texts: list[tuple[MessageRef, ConversationRef, str]] = []
        self.edits: list[tuple[MessageRef, str]] = []
        self.interactions: list[
            tuple[MessageRef, ConversationRef, InteractionPrompt]
        ] = []
        self.outcomes: list[tuple[MessageRef, InteractionOutcome]] = []
        self.files: list[tuple[MessageRef, ConversationRef, OutboundFile]] = []
        self.file_error: Exception | None = None
        self.interaction_error: Exception | None = None
        self.finish_error: Exception | None = None
        self.transcribed_audio: list[InboundAudio] = []

    def restore_conversation(
        self, conversation: ConversationRef, actor: ActorRef
    ) -> bool:
        return conversation.platform == self.name and conversation.bot_id == "cli_bot"

    async def start(
        self, _message_handler: Any, _interaction_handler: Any
    ) -> None:
        pass

    async def wait(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def transcribe_audio(self, audio: InboundAudio) -> str:
        self.transcribed_audio.append(audio)
        return audio.transcript.strip() if audio.transcript else ""

    async def send_text(
        self, conversation: ConversationRef, text: str
    ) -> MessageRef:
        message = MessageRef(
            conversation, f"message-{len(self.sent) + 1}"
        )
        self.sent.append((message, conversation, text))
        return message

    async def edit_text(self, message: MessageRef, text: str) -> None:
        self.edits.append((message, text))

    async def send_final_text(
        self, conversation: ConversationRef, text: str
    ) -> MessageRef:
        message = await self.send_text(conversation, text)
        self.final_texts.append((message, conversation, text))
        return message

    async def send_notice_text(
        self, conversation: ConversationRef, text: str
    ) -> MessageRef:
        message = await self.send_text(conversation, text)
        self.notice_texts.append((message, conversation, text))
        return message

    async def send_file(
        self, conversation: ConversationRef, file: OutboundFile
    ) -> MessageRef:
        if self.file_error is not None:
            raise self.file_error
        message = MessageRef(conversation, f"file-{len(self.files) + 1}")
        self.files.append((message, conversation, file))
        return message

    async def present_interaction(
        self, conversation: ConversationRef, prompt: InteractionPrompt
    ) -> MessageRef:
        if self.interaction_error is not None:
            raise self.interaction_error
        message = MessageRef(
            conversation, f"interaction-{len(self.interactions) + 1}"
        )
        self.interactions.append((message, conversation, prompt))
        return message

    async def finish_interaction(
        self, message: MessageRef, outcome: InteractionOutcome
    ) -> None:
        if self.finish_error is not None:
            raise self.finish_error
        self.outcomes.append((message, outcome))


def _message(
    text: str,
    *,
    user_id: str = "ou_user",
    conversation_id: str = "oc_direct",
    images: tuple[InboundImage, ...] = (),
    videos: tuple[InboundVideo, ...] = (),
    files: tuple[InboundFile, ...] = (),
) -> InboundMessage:
    conversation = ConversationRef("feishu", "cli_bot", conversation_id)
    return InboundMessage(
        conversation=conversation,
        actor=ActorRef(user_id),
        text=text,
        timestamp=1.0,
        message_id="om_inbound",
        images=images,
        videos=videos,
        files=files,
    )


def _interaction(
    source: MessageRef,
    *,
    user_id: str = "ou_user",
    interaction_id: str | None = None,
    response: ApprovalResponse | QuestionResponse | None = None,
) -> InboundInteraction:
    return InboundInteraction(
        source=source,
        actor=ActorRef(user_id),
        interaction_id=interaction_id,
        response=response,
    )


def _approval(approval_id: str = "approval-1") -> ApprovalRequest:
    return ApprovalRequest(
        id=approval_id,
        session_id="session-1",
        tool_name="Shell",
        action="Run command",
        input_display={"command": "touch approved.txt"},
    )


def _question_request(
    question_id: str = "question-1",
    *,
    allow_other: bool = True,
) -> QuestionRequest:
    return QuestionRequest(
        id=question_id,
        session_id="session-1",
        questions=(
            Question(
                id="q1",
                text="Pick one",
                header="Choice",
                options=(
                    QuestionOption(id="one", label="One"),
                    QuestionOption(id="two", label="Two"),
                ),
                allow_other=allow_other,
                other_label="Something else",
            ),
        ),
    )


def _control_session(
    *,
    busy: bool = False,
    model: str = "kimi-code/k3",
    thinking: str = "high",
    plan_mode: bool = False,
    pending_interaction: str = "none",
    usage: SessionUsage | None = None,
) -> dict[str, Any]:
    return {
        "id": "session-control",
        "title": "Control session",
        "busy": busy,
        "pending_interaction": pending_interaction,
        "metadata": {"cwd": "/tmp/control"},
        "agent_config": {
            "model": model,
            "thinking": thinking,
            "permission_mode": "manual",
            "plan_mode": plan_mode,
        },
        "usage": usage or SessionUsage(10, 20, 3, 4, 30, 120),
    }


def _task(task_id: str, status: TaskStatus = "running") -> TaskInfo:
    return TaskInfo(
        id=task_id,
        session_id="session-control",
        kind="subagent",
        description=f"Work for {task_id}",
        status=status,
        command=None,
        created_at="2026-07-23T10:55:54.937Z",
    )


def _goal(
    *,
    objective: str = "Ship the bridge",
    status: GoalStatus = "active",
    completion_criterion: str | None = None,
    terminal_reason: str | None = None,
) -> GoalInfo:
    return GoalInfo(
        id="goal-1",
        objective=objective,
        completion_criterion=completion_criterion,
        status=status,
        turns_used=3,
        tokens_used=4200,
        wall_clock_ms=65_000,
        budget=GoalBudget(
            token_budget=10_000,
            turn_budget=8,
            wall_clock_budget_ms=120_000,
            remaining_tokens=5800,
            remaining_turns=5,
            remaining_wall_clock_ms=55_000,
            token_budget_reached=False,
            turn_budget_reached=False,
            wall_clock_budget_reached=False,
            over_budget=False,
        ),
        terminal_reason=terminal_reason,
    )


def _bind_control_session(store: StateStore) -> None:
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-control",
                    workspace="/tmp/control",
                    permission_mode="manual",
                    delivery=DeliveryRoute(
                        platform="feishu",
                        bot_id="cli_bot",
                        conversation_id="oc_direct",
                        actor_id="ou_user",
                    ),
                )
            }
        )
    )


async def test_first_message_creates_manual_session_and_persists_binding(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    workspace = tmp_path / "workspace"
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("  hello from Feishu  "))
    finally:
        await router.close()

    assert client.created == [
        (
            str(workspace.resolve()),
            "hello from Feishu",
                {"model": "kimi-code/k3", "permission_mode": "manual", "swarm_mode": False},
        )
    ]
    assert client.prompts == [
        (
            "session-1",
            PromptContent(text="hello from Feishu"),
            {"permission_mode": "manual"},
        )
    ]
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-1"
    assert binding.workspace == str(workspace.resolve())
    assert binding.permission_mode == "manual"


@pytest.mark.parametrize(
    "supports_interactions, permission_mode", [(True, "manual"), (False, "auto")]
)
@pytest.mark.parametrize("new_command", [False, True])
async def test_missing_permission_mode_readback_is_accepted(
    tmp_path: Path,
    supports_interactions: bool,
    permission_mode: str,
    new_command: bool,
) -> None:
    client = FakeKimiClient()
    client.status_permission_modes["session-1"] = None
    adapter = FakeAdapter(supports_interactions=supports_interactions)
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        if new_command:
            await router.handle_inbound(adapter, _message("/new"))
            assert client.prompts == []
        await router.handle_inbound(adapter, _message("first"))
        await router.handle_inbound(adapter, _message("second"))
    finally:
        await router.close()

    assert client.profile_updates == [
        ("session-1", {"permission_mode": permission_mode}),
    ]
    assert [profile for _session_id, _content, profile in client.prompts] == [
        {"permission_mode": permission_mode},
        {"permission_mode": permission_mode},
    ]
    assert client.subscriptions == ["session-1"]
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-1"
    assert binding.permission_mode == permission_mode


@pytest.mark.parametrize("supports_interactions", [True, False])
async def test_mismatched_permission_mode_readback_is_rejected(
    tmp_path: Path,
    supports_interactions: bool,
) -> None:
    client = FakeKimiClient()
    client.status_permission_modes["session-1"] = "yolo"
    adapter = FakeAdapter(supports_interactions=supports_interactions)
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        with pytest.raises(
            KimiServerProtocolError, match="did not bind permission mode"
        ):
            await router.handle_inbound(adapter, _message("first"))
    finally:
        await router.close()

    assert store.load().bindings == {}
    assert client.prompts == []


@pytest.mark.parametrize(
    "inspection_commands",
    [(), ("/status", "/tasks", "/history")],
    ids=["no-inbound-message", "inspection-commands"],
)
@pytest.mark.parametrize("permission_mode_reported", [True, False])
async def test_runtime_restart_restores_cron_delivery(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    inspection_commands: tuple[str, ...],
    permission_mode_reported: bool,
) -> None:
    """A saved binding must receive autonomous turns after a process restart."""

    store = StateStore(tmp_path / "state.json")
    workspace = tmp_path / "workspace"
    seed_client = FakeKimiClient()
    seed_router = ChatRouter(
        seed_client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    # Persist through the public inbound path so the test does not prescribe
    # a state schema or guess a chat destination from the actor's ID.
    original_message = _message("/new", conversation_id="oc_cron_destination")
    try:
        await seed_router.handle_inbound(FakeAdapter(), original_message)
    finally:
        await seed_router.close()
    session_id = next(iter(store.load().bindings.values())).session_id

    class RuntimeClient(FakeKimiClient):
        async def __aenter__(self) -> RuntimeClient:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            pass

    class RuntimeSupervisor:
        async def __aenter__(self) -> RuntimeSupervisor:
            return self

        async def __aexit__(self, *_exc: object) -> None:
            pass

    cron_reply = "Cron completed after restart without a new prompt."

    class RuntimeAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.running = asyncio.Event()
            self.stopped = asyncio.Event()
            self.delivered = asyncio.Event()
            self.on_message: InboundHandler | None = None

        async def start(
            self, on_message: InboundHandler, _on_interaction: Any
        ) -> None:
            self.on_message = on_message

        async def wait(self) -> None:
            self.running.set()
            await self.stopped.wait()

        async def stop(self) -> None:
            self.stopped.set()

        async def send_text(
            self, conversation: ConversationRef, text: str
        ) -> MessageRef:
            message = await super().send_text(conversation, text)
            if text == cron_reply:
                self.delivered.set()
            return message

    # Only the server's sessions and the saved bridge state survive restart;
    # the new client and adapter have no old subscriptions or routing context.
    client = RuntimeClient()
    client.sessions = seed_client.sessions
    if not permission_mode_reported:
        client.status_permission_modes[session_id] = None
    adapter = RuntimeAdapter()
    stop_requests: list[asyncio.Event] = []
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        f'default_workspace = "{workspace.as_posix()}"\n'
        f'state_path = "{store.path.as_posix()}"\n',
        encoding="utf-8",
    )
    monkeypatch.setattr(
        main_module, "KimiServerSupervisor", lambda **_kwargs: RuntimeSupervisor()
    )
    monkeypatch.setattr(main_module, "KimiServerClient", lambda **_kwargs: client)
    monkeypatch.setattr(main_module, "_build_adapter", lambda _config: adapter)
    monkeypatch.setattr(
        main_module,
        "_install_shutdown_signal_handlers",
        lambda _loop, event: stop_requests.append(event),
    )

    runtime = asyncio.create_task(main_module.run(config_path))
    try:
        await asyncio.wait_for(adapter.running.wait(), timeout=1)
        assert adapter.on_message is not None
        for command in inspection_commands:
            await adapter.on_message(
                adapter, replace(original_message, text=command)
            )

        # Exercise the actual event consumer, not dispatch_event directly.
        # Cron turns are autonomous and do not carry a user prompt ID.
        client.emit(
            session_id,
            _event("turn.started", turnId=1, origin={"kind": "cron_job"}),
        )
        client.emit(
            session_id, _event("assistant.delta", delta=cron_reply, offset=0)
        )
        client.emit(
            session_id, _event("turn.ended", turnId=1, reason="completed")
        )
        try:
            await asyncio.wait_for(adapter.delivered.wait(), timeout=1)
        except TimeoutError:
            pytest.fail(
                "The restarted bridge did not deliver the autonomous cron reply"
            )

        replies = [
            (conversation, text)
            for _ref, conversation, text in adapter.sent
            if text == cron_reply
        ]
        assert replies == [(original_message.conversation, cron_reply)]
        assert client.created == []
        assert client.prompts == []
        assert next(iter(store.load().bindings.values())).session_id == session_id
    finally:
        if stop_requests:
            stop_requests[0].set()
        await asyncio.wait_for(runtime, timeout=1)


async def test_bound_inspection_command_restores_stream_after_state_upgrade(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-control",
                    workspace="/tmp/control",
                    permission_mode="manual",
                )
            }
        )
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/status"))
    finally:
        await router.close()

    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.delivery == DeliveryRoute(
        platform="feishu",
        bot_id="cli_bot",
        conversation_id="oc_direct",
        actor_id="ou_user",
    )
    assert client.stream_actions == [("subscribe", "session-control")]


@pytest.mark.parametrize("active", [None, "feishu:cli_bot:ou_user"])
async def test_restore_requires_an_explicit_active_conversation(
    tmp_path: Path, active: str | None
) -> None:
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.active_conversation = active
    store.save(state)
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    router = ChatRouter(
        client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3"
    )
    try:
        await router.restore(FakeAdapter())
        assert client.subscriptions == (["session-control"] if active else [])
        assert client.prompts == []
    finally:
        await router.close()


@pytest.mark.parametrize(
    "route_change", [{"platform": "qq"}, {"bot_id": "another-bot"}]
)
async def test_restore_rejects_a_route_for_another_adapter(
    tmp_path: Path, route_change: dict[str, str]
) -> None:
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    key = "feishu:cli_bot:ou_user"
    binding = state.bindings[key]
    assert binding.delivery is not None
    state.bindings[key] = replace(
        binding, delivery=replace(binding.delivery, **route_change)
    )
    state.active_conversation = key
    store.save(state)
    client = FakeKimiClient()
    router = ChatRouter(
        client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3"
    )
    try:
        await router.restore(FakeAdapter())
        assert client.subscriptions == []
        assert client.profile_updates == []
        assert store.load() == state
    finally:
        await router.close()


async def test_restore_keeps_only_the_last_active_conversation(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    key = "feishu:cli_bot:ou_user"
    state.bindings["feishu:cli_bot:other"] = replace(
        state.bindings[key],
        session_id="inactive-session",
        delivery=DeliveryRoute("feishu", "cli_bot", "other-chat", "other"),
    )
    state.active_conversation = key
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(
        client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3"
    )
    try:
        await router.restore(adapter)
        assert client.subscriptions == ["session-control"]
        assert store.load() == state
    finally:
        await router.close()


async def test_first_video_message_uses_a_video_session_title(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter,
            _message(
                "",
                videos=(
                    InboundVideo(
                        b"video",
                        "video/mp4",
                        "clip.mp4",
                    ),
                ),
            ),
        )
    finally:
        await router.close()

    assert client.created[0][1] == "Video message"


async def test_first_message_repairs_discarded_create_model_once(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.create_model_persists = False
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("first"))
        await router.handle_inbound(adapter, _message("second"))
    finally:
        await router.close()

    assert client.profile_updates == [
        (
            "session-1",
            {"model": "kimi-code/k3", "permission_mode": "manual"},
        )
    ]
    assert [profile for _session_id, _content, profile in client.prompts] == [
        {"permission_mode": "manual"},
        {"permission_mode": "manual"},
    ]


async def test_new_binding_is_not_persisted_until_model_is_confirmed(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.create_model_persists = False
    client.model_updates_persist = False
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    adapter = FakeAdapter()
    try:
        with pytest.raises(KimiServerProtocolError, match="did not bind model"):
            await router.handle_inbound(adapter, _message("first"))
    finally:
        await router.close()

    assert store.load().bindings == {}
    assert client.prompts == []
    assert adapter.sent == []


async def test_persisted_unbound_session_repairs_model_once_and_keeps_mode(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-restored",
                    workspace=str(tmp_path),
                    permission_mode="auto",
                )
            }
        )
    )
    client.sessions = [
        {
            "id": "session-restored",
            "title": "Restored",
            "busy": False,
            "metadata": {"cwd": str(tmp_path)},
            "agent_config": {"permission_mode": "auto"},
        }
    ]
    client.status_models["session-restored"] = None
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("after restart"))
    finally:
        await router.close()

    assert client.stream_actions == [("subscribe", "session-restored")]
    assert client.prompts[0][2]["permission_mode"] == "auto"
    assert client.profile_updates == [
        (
            "session-restored",
            {"model": "kimi-code/k3", "permission_mode": "auto"},
        )
    ]


async def test_persisted_selected_model_is_not_replaced_by_startup_default(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-restored",
                    workspace=str(tmp_path),
                    permission_mode="auto",
                )
            }
        )
    )
    client.sessions = [
        {
            "id": "session-restored",
            "title": "Restored",
            "busy": False,
            "metadata": {"cwd": str(tmp_path)},
            "agent_config": {
                "model": "kimi-code/selected",
                "permission_mode": "auto",
            },
        }
    ]
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/startup",
    )
    try:
        await router.handle_inbound(adapter, _message("after restart"))
    finally:
        await router.close()

    assert client.profile_updates == []
    assert client.prompts == [
        (
            "session-restored",
            PromptContent(text="after restart"),
            {"permission_mode": "auto"},
        )
    ]


async def test_cross_conversation_prompts_keep_independent_active_streams(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter_a = FakeAdapter()
    adapter_b = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter_a, _message("start A"))
        client.sessions[0]["busy"] = True
        active = router._active
        assert active is not None
        active_task = active.task
        assert active_task is not None
        assert not active_task.done()

        await router.handle_inbound(
            adapter_b,
            _message("start B", user_id="ou_other", conversation_id="oc_other"),
        )

        assert adapter_b.final_texts == []
        assert [prompt[0] for prompt in client.prompts] == ["session-1", "session-2"]
        assert client.stream_actions == [("subscribe", "session-1"), ("subscribe", "session-2")]
        assert set(router._observers) == {"session-1", "session-2"}
        assert active.task is active_task
        assert not active_task.done()
    finally:
        await router.close()

    assert router._active is None
    assert active_task.cancelled()


async def test_close_after_runtime_stream_failure_is_clean(tmp_path: Path) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    await router.handle_inbound(adapter, _message("start the stream"))
    client.fail_stream(
        "session-1",
        KimiServerAPIError(42901, "provider failed after subscription"),
    )
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    await router.close()


async def test_runtime_stream_failure_is_reported_to_chat(tmp_path: Path) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("start the stream"))
        client.fail_stream(
            "session-1",
            KimiServerProtocolError("persistent WebSocket contract failure"),
        )

        await _wait_for(lambda: len(adapter.final_texts) == 1)

        assert "event delivery stopped" in adapter.final_texts[0][2]
        assert "retry" in adapter.final_texts[0][2]
        assert router._active is not None
        assert router._active.task is None
    finally:
        await router.close()


async def test_bridge_commands_switch_stop_and_mode(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        {
            "id": "session-a",
            "title": "Alpha",
            "busy": False,
            "metadata": {"cwd": "/tmp/alpha"},
            "agent_config": {"permission_mode": "auto"},
        },
        {
            "id": "session-b",
            "title": "Beta",
            "busy": True,
            "metadata": {"cwd": "/tmp/beta"},
            "agent_config": {"permission_mode": "manual"},
        },
    ]
    adapter = FakeAdapter(message_limit=4000)
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-a",
                    workspace="/tmp/alpha",
                    permission_mode="auto",
                    render_thinking=True,
                )
            }
        )
    )
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/help"))
        await router.handle_inbound(adapter, _message("/sessions"))
        await router.handle_inbound(adapter, _message("/switch 2"))
        await router.handle_inbound(adapter, _message("/mode yolo"))
        await router.handle_inbound(adapter, _message("/stop"))
    finally:
        await router.close()

    texts = [text for _message, _conversation, text in adapter.sent]
    help_text = next(text for text in texts if text.startswith("**Commands**"))
    for command in (
        "/mode",
        "/model",
        "/secondary-model",
        "/effort",
        "/plan",
        "/status",
        "/title",
        "/usage",
        "/tasks",
        "/skills",
        "/mcp",
        "/compact",
        "/undo",
        "/goal",
        "/files",
        "/render-thinking",
        "/reload",
    ):
        assert f"**{command}**" in help_text
    assert any(all(value in text for value in ("Alpha", "idle", "Beta", "busy")) for text in texts)
    assert any("Switched to **Beta**" in text for text in texts)
    assert not any("session-b" in text for text in texts)
    assert any("Permission mode: yolo" in text for text in texts)
    assert any(text == "Stopped." for text in texts)
    assert client.profile_updates == [("session-b", {"permission_mode": "yolo"})]
    assert client.stopped == ["session-b"]
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-b"
    assert binding.permission_mode == "yolo"
    assert binding.render_thinking is True


async def test_reload_preserves_binding_and_stream_and_refreshes_defaults(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(model="kimi-code/selected", plan_mode=True)]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    binding_before = store.load().bindings.copy()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("before reload"))
        active = router._active
        client.sessions[0]["agent_config"]["permission_mode"] = "auto"
        client.default_model = "kimi-code/next"

        await router.handle_inbound(adapter, _message("/reload"))
        assert router._active is active
        assert store.load().bindings == binding_before
        assert client.sessions[0]["agent_config"]["model"] == "kimi-code/selected"
        assert client.sessions[0]["agent_config"]["plan_mode"] is True
        await router.handle_inbound(adapter, _message("after reload"))
        assert client.prompts[-1][0] == "session-control"
        await router.handle_inbound(adapter, _message("/new"))
    finally:
        await router.close()

    assert client.reloads == ["session-control"]
    assert client.profile_updates == [
        ("session-control", {"permission_mode": "manual"})
    ]
    assert client.created[-1][2]["model"] == "kimi-code/next"
    assert client.stopped == []


@pytest.mark.parametrize(
    ("command", "bound", "busy"),
    [("/reload now", True, False), ("/reload", False, False), ("/reload", True, True)],
)
async def test_reload_rejects_arguments_unbound_and_busy_sessions(
    tmp_path: Path, command: str, bound: bool, busy: bool,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=busy)]
    store = StateStore(tmp_path / "state.json")
    if bound:
        _bind_control_session(store)
    before = store.load().bindings.copy()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()

    assert client.reloads == []
    assert client.created == []
    assert client.profile_updates == []
    assert client.stopped == []
    assert store.load().bindings == before
    assert len(adapter.sent) == 1


async def test_reload_leaves_another_conversations_stream_running(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter, _message("other work", user_id="ou_other", conversation_id="oc_other")
        )
        active = router._active
        assert active is not None
        task = active.task
        await router.handle_inbound(adapter, _message("/reload"))
        assert router._active is active
        assert task is not None and not task.done()
    finally:
        await router.close()

    assert client.reloads == ["session-control"]
    assert client.stopped == []


async def test_model_and_effort_commands_use_exact_catalog_and_profile_inheritance(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.models.extend(
        (
            ModelInfo(
                alias="kimi-code/other",
                provider="kimi-code",
                display_name="Other",
                max_context_size=131_072,
                capabilities=("thinking",),
                support_efforts=("low", "high"),
                default_effort="high",
            ),
            ModelInfo(
                alias="kimi-code/legacy",
                provider="kimi-code",
                display_name="Legacy",
                max_context_size=131_072,
                capabilities=("thinking", "always_thinking"),
                support_efforts=(),
                default_effort=None,
            ),
            ModelInfo(
                alias="kimi-code/fast",
                provider="kimi-code",
                display_name="Fast",
                max_context_size=131_072,
                capabilities=(),
                support_efforts=(),
                default_effort=None,
            ),
        )
    )
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="startup-default",
    )
    try:
        await router.handle_inbound(adapter, _message("/model"))
        await router.handle_inbound(adapter, _message("/model K3"))
        await router.handle_inbound(adapter, _message("/effort"))
        await router.handle_inbound(adapter, _message("/effort off"))
        await router.handle_inbound(adapter, _message("/effort max"))
        await router.handle_inbound(
            adapter, _message("/model kimi-code/other")
        )
        await router.handle_inbound(
            adapter, _message("/model kimi-code/legacy")
        )
        await router.handle_inbound(adapter, _message("/effort"))
        await router.handle_inbound(adapter, _message("/effort off"))
        await router.handle_inbound(
            adapter, _message("/model kimi-code/fast")
        )
        await router.handle_inbound(adapter, _message("/effort high"))
        await router.handle_inbound(adapter, _message("/effort off"))
        await router.handle_inbound(adapter, _message("profile survives"))
    finally:
        await router.close()

    texts = [text for _message_ref, _conversation, text in adapter.sent]
    catalog = next(text for text in texts if "Available models" in text)
    for model in client.models:
        assert any(model.alias in line and model.display_name in line for line in catalog.splitlines())
    legacy = catalog.split("kimi-code/legacy", 1)[1].split("kimi-code/fast", 1)[0]
    assert "on" in legacy
    assert any("Unknown model alias: K3" in text for text in texts)
    assert any("Valid choices: low, high, max" in text for text in texts)
    assert any(
        "Unsupported effort for kimi-code/k3: off" in text for text in texts
    )
    assert any("max -> high" in text for text in texts)
    assert any("high -> on" in text for text in texts)
    assert any("Valid choices: on" in text for text in texts)
    assert any(
        "Unsupported effort for kimi-code/legacy: off" in text
        for text in texts
    )
    assert any("on -> off" in text for text in texts)
    assert any("Unsupported effort for kimi-code/fast" in text for text in texts)
    assert client.profile_updates == [
        ("session-control", {"thinking": "max"}),
        (
            "session-control",
            {"model": "kimi-code/other", "thinking": "high"},
        ),
        (
            "session-control",
            {"model": "kimi-code/legacy", "thinking": "on"},
        ),
        (
            "session-control",
            {"model": "kimi-code/fast", "thinking": "off"},
        ),
    ]
    assert client.prompts[-1][2] == {"permission_mode": "manual"}


async def test_secondary_model_command_updates_global_pool_without_a_session(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.models.append(
        ModelInfo(
            alias="kimi-code/fast",
            provider="kimi-code",
            display_name="Fast",
            max_context_size=131_072,
            capabilities=(),
            support_efforts=(),
            default_effort=None,
        )
    )
    client.secondary_model = SecondaryModelConfig(
        default_model="kimi-code/k3",
        models=(("kimi-code/k3", "hard tasks"),),
        force=False,
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/secondary-model"))
        await router.handle_inbound(
            adapter, _message("/secondary-model K3")
        )
        await router.handle_inbound(
            adapter, _message("/secondary-model kimi-code/fast")
        )
        await router.handle_inbound(adapter, _message("/secondary-model"))
    finally:
        await router.close()

    texts = [text for _message_ref, _conversation, text in adapter.sent]
    listings = [text for text in texts if "**Available models**" in text]
    default_row = next(line for line in listings[0].splitlines() if "kimi-code/k3" in line and "pool" in line)
    assert "default" in default_row
    assert "hard tasks" in listings[0]
    default_row = next(line for line in listings[1].splitlines() if "kimi-code/fast" in line and "pool" in line)
    assert "default" in default_row
    assert any("Unknown model alias: K3" in text for text in texts)
    assert client.secondary_model_updates == ["kimi-code/fast"]
    assert client.sessions == []


@pytest.mark.parametrize(
    ("argument", "updates"),
    [
        ("set kimi-code/k3 Complex reasoning and debugging", [("kimi-code/k3", "Complex reasoning and debugging")]),
        ("set kimi-code/k3 多语言任务\nKeep API Names", [("kimi-code/k3", "多语言任务\nKeep API Names")]),
        ("set", []),
        ("set kimi-code/k3", []),
        ("set unknown Useful description", []),
    ],
)
async def test_secondary_model_entry_command_parses_and_validates_without_a_session(
    tmp_path: Path, argument: str, updates: list[tuple[str, str]],
) -> None:
    client = FakeKimiClient()
    client.secondary_model = SecondaryModelConfig("kimi-code/k3", None, False)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message(f"/secondary-model {argument}"))
    finally:
        await router.close()

    assert client.secondary_model_entry_updates == updates
    assert client.secondary_model_updates == []
    assert client.sessions == []
    assert len(adapter.sent) == 1


async def test_secondary_model_listing_includes_unavailable_pool_entries(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.secondary_model = SecondaryModelConfig(
        "missing-alias", (("missing-alias", "Specialized reasoning"),), False
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/secondary-model"))
    finally:
        await router.close()

    text = adapter.sent[-1][2]
    assert "missing-alias" in text and "Specialized reasoning" in text
    assert "kimi-code/k3" in text
    assert client.secondary_model_entry_updates == []


async def test_plan_is_explicit_idle_only_and_idempotent(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(plan_mode=False)]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/plan"))
        await router.handle_inbound(adapter, _message("/plan on"))
        await router.handle_inbound(adapter, _message("/plan on"))
        await router.handle_inbound(adapter, _message("/plan off"))
        await router.handle_inbound(adapter, _message("/plan toggle"))
    finally:
        await router.close()

    assert client.profile_updates == [
        ("session-control", {"plan_mode": True}),
        ("session-control", {"plan_mode": False}),
    ]
    texts = [text for _message_ref, _conversation, text in adapter.sent]
    assert texts[0] == "Current plan mode: off"
    assert any("already: on" in text for text in texts)
    assert any("Usage: /plan" in text for text in texts)


async def test_status_title_and_usage_report_session_owned_values(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(
            busy=True,
            thinking="max",
            plan_mode=True,
            pending_interaction="question",
            usage=SessionUsage(100, 40, 25, 5, 300, 1200),
        )
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/title"))
        await router.handle_inbound(
            adapter, _message("/title   Exact  Title  ")
        )
        await router.handle_inbound(adapter, _message("/status"))
        await router.handle_inbound(adapter, _message("/usage"))
        client.sessions[0]["usage"] = SessionUsage(
            None, None, None, None, None, None
        )
        await router.handle_inbound(adapter, _message("/usage"))
    finally:
        await router.close()

    texts = [text for _message_ref, _conversation, text in adapter.sent]
    assert "Title: Control session" in texts
    assert "Title: Exact  Title" in texts
    status_text = next(text for text in texts if "session-control" in text and "Exact  Title" in text)
    assert all(value in status_text for value in ("busy", "question", "max", "manual", "0.28.1"))
    assert "Plan: on" in status_text
    usage_text = next(text for text in texts if "Input tokens: 100" in text)
    assert "Cache-read tokens: 25" in usage_text
    context_line = next(line for line in usage_text.splitlines() if line.startswith("Context:"))
    assert "300/1200" in context_line and "25.0%" in context_line
    assert "█" in context_line and "░" in context_line
    assert "Turns:" not in usage_text
    assert "Cost:" not in usage_text
    assert texts[-1].count("unknown") >= 5
    assert client.profile_updates == [
        ("session-control", {"title": "Exact  Title"})
    ]


async def test_empty_session_uses_configured_default_as_effective_model(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(model="", thinking="off")]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/model"))
        await router.handle_inbound(adapter, _message("/effort"))
        await router.handle_inbound(adapter, _message("/status"))
        await router.handle_inbound(adapter, _message("/effort high"))
    finally:
        await router.close()

    texts = [text for _message_ref, _conversation, text in adapter.sent]
    assert "kimi-code/k3" in texts[0].split("Available models", 1)[0]
    assert "Valid choices: low, high, max" in texts[1]
    assert "Model: kimi-code/k3" in texts[2]
    assert client.profile_updates == [
        ("session-control", {"thinking": "high"})
    ]


async def test_task_commands_filter_bound_output_and_cancel_while_busy(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    running = TaskInfo(
        id="task-running",
        session_id="session-control",
        kind="bash",
        description="Bash: sleep 60",
        status="running",
        command="sleep 60",
        created_at="2026-07-23T10:55:54.937Z",
        started_at="2026-07-23T10:55:54.937Z",
        output_preview="last output",
        output_bytes=10000,
    )
    completed = TaskInfo(
        id="task-complete",
        session_id="session-control",
        kind="subagent",
        description="Finished helper",
        status="completed",
        command=None,
        created_at="2026-07-23T10:54:54.937Z",
        started_at="2026-07-23T10:54:54.937Z",
        completed_at="2026-07-23T10:55:54.956Z",
        output_preview="\n",
        output_bytes=1,
    )
    client.tasks["session-control"] = [running, completed]
    client.task_details[("session-control", "task-running")] = running
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/tasks"))
        await router.handle_inbound(adapter, _message("/tasks all"))
        await router.handle_inbound(adapter, _message("/tasks completed"))
        await router.handle_inbound(adapter, _message("/tasks running"))
        await router.handle_inbound(
            adapter, _message("/tasks show task-running")
        )
        await router.handle_inbound(
            adapter, _message("/tasks cancel task-running")
        )
        await router.handle_inbound(adapter, _message("/tasks unknown"))
    finally:
        await router.close()

    assert client.task_list_calls == [
        ("session-control", "running"),
        ("session-control", None),
        ("session-control", "completed"),
    ]
    assert client.task_detail_calls == [
        ("session-control", "task-running", 8192)
    ]
    assert client.cancelled_tasks == [("session-control", "task-running")]
    texts = [text for _message_ref, _conversation, text in adapter.sent]
    task_list = texts[0]
    assert "**Running tasks · 1**" in task_list
    assert "Command · `sleep 60`" in task_list
    assert "`task-running`" not in task_list
    assert "`task-complete`" not in task_list
    all_tasks = texts[1]
    assert "**Tasks · 2**" in all_tasks
    assert all_tasks.index("Running") < all_tasks.index("Completed")
    assert "**Completed tasks · 1**" in texts[2]
    detail = texts[4]
    assert "**Command**\n`sleep 60`" in detail
    assert "Task ID: `task-running`" in detail
    assert "**Output tail · 9.8 KiB**\nlast output" in detail
    assert "Started 2026-07-23 10:55:54 UTC" in detail
    assert any(text == "Cancelled task." for text in texts)
    assert any("Usage: /tasks" in text for text in texts)


async def test_task_numbers_follow_display_order_until_next_listing(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    tasks = [
        _task("task-completed", "completed"),
        _task("task-cancelled", "cancelled"),
        _task("task-failed", "failed"),
        _task("task-running"),
    ]
    client.tasks["session-control"] = tasks
    client.task_details = {(task.session_id, task.id): task for task in tasks}
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter(message_limit=None)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/tasks all"))
        displayed = adapter.sent[-1][2]
        entries = [
            block
            for block in displayed.split("\n\n")
            if block[:2].endswith(".") and block[0].isdigit()
        ]
        expected_ids = [
            "task-running",
            "task-failed",
            "task-cancelled",
            "task-completed",
        ]
        expected_labels = ["Running", "Failed", "Cancelled", "Completed"]
        assert len(entries) == len(expected_ids)
        for index, (entry, label) in enumerate(zip(entries, expected_labels), 1):
            assert entry.startswith(f"{index}. ")
            assert label in entry
            assert "`task-" not in entry

        # The live order and statuses change after the list was displayed.
        client.tasks["session-control"] = [
            replace(task, status="completed") for task in reversed(tasks)
        ]
        for index in range(1, 5):
            await router.handle_inbound(adapter, _message(f"/tasks show {index}"))
        await router.handle_inbound(adapter, _message("/tasks cancel 1"))
    finally:
        await router.close()

    assert client.task_list_calls == [("session-control", None)]
    assert client.task_detail_calls == [
        ("session-control", task_id, 8192) for task_id in expected_ids
    ]
    assert client.cancelled_tasks == [("session-control", "task-running")]


async def test_task_filters_replace_numbers_and_reject_unavailable_choices(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    running = _task("task-running")
    completed = _task("task-completed", "completed")
    client.tasks["session-control"] = [running, completed]
    client.task_details[(completed.session_id, completed.id)] = completed
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        for verb in ("show", "cancel"):
            await router.handle_inbound(adapter, _message(f"/tasks {verb} 1"))
        assert client.task_detail_calls == client.cancelled_tasks == []
        assert all("/tasks" in text for _ref, _chat, text in adapter.sent)

        await router.handle_inbound(adapter, _message("/tasks"))
        for selector in ("0", "2"):
            for verb in ("show", "cancel"):
                await router.handle_inbound(
                    adapter, _message(f"/tasks {verb} {selector}")
                )
        assert client.task_detail_calls == client.cancelled_tasks == []

        await router.handle_inbound(adapter, _message("/tasks cancel 1"))
        await router.handle_inbound(adapter, _message("/tasks completed"))
        await router.handle_inbound(adapter, _message("/tasks show 1"))
        await router.handle_inbound(adapter, _message("/tasks failed"))
        for verb in ("show", "cancel"):
            await router.handle_inbound(adapter, _message(f"/tasks {verb} 1"))
    finally:
        await router.close()

    assert client.task_detail_calls == [("session-control", completed.id, 8192)]
    assert client.cancelled_tasks == [("session-control", running.id)]
    assert client.task_list_calls == [
        ("session-control", "running"),
        ("session-control", "completed"),
        ("session-control", "failed"),
    ]


@pytest.mark.parametrize("scope", ["actor", "chat", "session"])
async def test_task_numbers_are_scoped_to_actor_chat_and_session(
    tmp_path: Path,
    scope: str,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        {**_control_session(), "id": "session-other"},
    ]
    task = _task("task-original")
    other_task = replace(task, id="task-other", session_id="session-other")
    for item in (task, other_task):
        client.tasks[item.session_id] = [item]
        client.task_details[(item.session_id, item.id)] = item
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.bindings["feishu:cli_bot:ou_other"] = state.bindings["feishu:cli_bot:ou_user"]
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    message = _message(
        "",
        user_id="ou_other" if scope == "actor" else "ou_user",
        conversation_id="oc_other" if scope == "chat" else "oc_direct",
    )
    selected = other_task if scope == "session" else task
    try:
        await router.handle_inbound(adapter, _message("/tasks"))
        if scope == "session":
            await router.handle_inbound(adapter, _message("/switch session-other"))
        for verb in ("show", "cancel"):
            await router.handle_inbound(
                adapter, replace(message, text=f"/tasks {verb} 1")
            )
        assert client.task_detail_calls == client.cancelled_tasks == []

        await router.handle_inbound(
            adapter, replace(message, text=f"/tasks show {selected.id}")
        )
        await router.handle_inbound(adapter, replace(message, text="/tasks"))
        await router.handle_inbound(adapter, replace(message, text="/tasks cancel 1"))
    finally:
        await router.close()

    assert client.task_detail_calls == [(selected.session_id, selected.id, 8192)]
    assert client.cancelled_tasks == [(selected.session_id, selected.id)]


async def test_partial_task_list_delivery_invalidates_numbers(tmp_path: Path) -> None:
    class FailingAdapter(FakeAdapter):
        fail_after: int | None = None

        async def send_final_text(
            self,
            conversation: ConversationRef,
            text: str,
        ) -> MessageRef:
            if len(self.final_texts) == self.fail_after:
                raise RuntimeError("delivery failed")
            return await super().send_final_text(conversation, text)

    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.tasks["session-control"] = [_task("task-old", "completed")]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FailingAdapter(message_limit=80)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/tasks all"))
        client.tasks["session-control"].append(_task("task-new"))
        adapter.fail_after = len(adapter.final_texts) + 1
        with pytest.raises(RuntimeError, match="delivery failed"):
            await router.handle_inbound(adapter, _message("/tasks all"))
        adapter.fail_after = None
        await router.handle_inbound(adapter, _message("/tasks cancel 1"))
        assert client.cancelled_tasks == []
        await router.handle_inbound(adapter, _message("/tasks all"))
        await router.handle_inbound(adapter, _message("/tasks cancel 1"))
    finally:
        await router.close()

    assert client.cancelled_tasks == [("session-control", "task-new")]


async def test_explicit_task_ids_bypass_number_selection(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    tasks = [_task("task-first"), _task("1"), _task("0001"), _task("987654321")]
    client.tasks["session-control"] = tasks
    client.task_details = {(task.session_id, task.id): task for task in tasks}
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        # Exact IDs work both before listing and when an ID collides with a number.
        for listed in (False, True):
            if listed:
                await router.handle_inbound(adapter, _message("/tasks"))
            for task in tasks:
                for verb in ("show", "cancel"):
                    await router.handle_inbound(
                        adapter, _message(f"/tasks {verb} id {task.id}")
                    )
        await router.handle_inbound(adapter, _message("/tasks show 1"))
        await router.handle_inbound(adapter, _message("/tasks cancel 1"))
    finally:
        await router.close()

    expected = [task.id for task in tasks] * 2 + ["task-first"]
    assert client.task_detail_calls == [
        ("session-control", task_id, 8192) for task_id in expected
    ]
    assert client.cancelled_tasks == [
        ("session-control", task_id) for task_id in expected
    ]
    assert client.task_list_calls == [("session-control", "running")]


@pytest.mark.parametrize("listed", [False, True])
async def test_long_task_numbers_reply_without_calling_task_api(
    tmp_path: Path,
    listed: bool,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.tasks["session-control"] = [_task("task-first")]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        if listed:
            await router.handle_inbound(adapter, _message("/tasks"))
        for selector in ("9" * 5000, "0" * 5000, "١" * 5000):
            for verb in ("show", "cancel"):
                before = len(adapter.sent)
                await router.handle_inbound(
                    adapter, _message(f"/tasks {verb} {selector}")
                )
                assert len(adapter.sent) > before
                assert "/tasks" in adapter.sent[-1][2]
    finally:
        await router.close()

    assert client.task_detail_calls == client.cancelled_tasks == []


@pytest.mark.parametrize(
    ("commands", "invalidated"),
    [
        (["/switch session-other", "/switch session-control"], True),
        (["/new", "/switch session-control"], True),
        (["/switch session-control"], False),
        (["/switch missing"], False),
        (["/mode auto"], False),
    ],
)
async def test_task_choices_follow_binding_changes_across_chats(
    tmp_path: Path,
    commands: list[str],
    invalidated: bool,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        {**_control_session(), "id": "session-other"},
    ]
    task = _task("task-first")
    client.tasks[task.session_id] = [task]
    client.task_details[(task.session_id, task.id)] = task
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        # Bindings are per actor, so a switch in another chat must also invalidate.
        await router.handle_inbound(
            adapter, _message("/tasks", conversation_id="oc_tasks")
        )
        for command in commands:
            await router.handle_inbound(adapter, _message(command))
        for verb in ("show", "cancel"):
            await router.handle_inbound(
                adapter, _message(f"/tasks {verb} 1", conversation_id="oc_tasks")
            )
        if invalidated:
            assert client.task_detail_calls == client.cancelled_tasks == []
            await router.handle_inbound(
                adapter, _message("/tasks", conversation_id="oc_tasks")
            )
            for verb in ("show", "cancel"):
                await router.handle_inbound(
                    adapter, _message(f"/tasks {verb} 1", conversation_id="oc_tasks")
                )
    finally:
        await router.close()

    assert client.task_detail_calls == [(task.session_id, task.id, 8192)]
    assert client.cancelled_tasks == [(task.session_id, task.id)]


async def test_task_detail_humanizes_duration_and_blank_output(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    task = TaskInfo(
        id="bash-finished",
        session_id="session-control",
        kind="bash",
        description="Bash: printf '\\n'",
        status="completed",
        command="printf '\\n'",
        created_at="2026-07-23T10:55:54.937Z",
        started_at="2026-07-23T10:55:54.937Z",
        completed_at="2026-07-23T10:56:54.956Z",
        output_preview="\n",
        output_bytes=1,
    )
    client.task_details[("session-control", task.id)] = task
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter, _message(f"/tasks show {task.id}")
        )
    finally:
        await router.close()

    detail = adapter.sent[0][2]
    assert "Completed" in detail and "bash" in detail
    assert "Ran 1 min · finished 2026-07-23 10:56:54 UTC" in detail
    assert "**Output tail · 1 B**\nNo visible output." in detail
    assert task.description not in detail


async def test_skills_activate_after_subscription_and_mcp_is_session_scoped(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.skills["session-control"] = [
        SkillInfo(
            name="harmless",
            description="Reply without tools",
            source="user",
            path="/tmp/harmless/SKILL.md",
        )
    ]
    client.tools["session-control"] = [
        ToolInfo("builtin", "Built in", "builtin"),
        ToolInfo("search", "Search docs", "mcp", "docs"),
        ToolInfo("lookup", "Look up records", "mcp", "records"),
        ToolInfo("orphan", "Missing server", "mcp"),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    try:
        await router.handle_inbound(adapter, _message("/skills"))
        await router.handle_inbound(
            adapter, _message("/skills run missing")
        )
        sent_before_activation = len(adapter.sent)
        await router.handle_inbound(
            adapter, _message("/skills run harmless focus tests")
        )
        assert len(adapter.sent) == sent_before_activation
        client.emit("session-control", _event("turn.started"))
        client.emit(
            "session-control",
            _event("assistant.delta", delta="SKILL_OK", offset=0),
        )
        await _wait_for(lambda: len(adapter.sent) == sent_before_activation + 1)
        client.snapshots["session-control"] = {
            "in_flight_turn": None,
            "messages": {
                "items": [
                    {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "SKILL_OK"}],
                    }
                ]
            },
        }
        client.emit("session-control", _event("turn.ended", reason="completed"))
        await asyncio.sleep(0)
        await router.handle_inbound(adapter, _message("/mcp"))
    finally:
        await router.close()

    assert client.activated_skills == [
        ("session-control", "harmless", "focus tests")
    ]
    assert client.activation_subscription_ready == [True]
    texts = [text for _message_ref, _conversation, text in adapter.sent]
    assert any("harmless" in text and "user" in text for text in texts)
    assert any("Unknown skill: missing" in text for text in texts)
    assert texts.count("SKILL_OK") == 1
    mcp_text = next(text for text in texts if text.startswith("MCP servers:")).replace("**", "")
    assert "docs\n- search — Search docs" in mcp_text
    assert "records\n- lookup — Look up records" in mcp_text
    assert "builtin" not in mcp_text
    assert "orphan" not in mcp_text


async def test_busy_state_matrix_allows_native_settings_and_task_controls(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    client.models.append(
        ModelInfo(
            alias="kimi-code/fast",
            provider="kimi-code",
            display_name="Fast",
            max_context_size=131_072,
            capabilities=(),
            support_efforts=(),
            default_effort=None,
        )
    )
    task = TaskInfo(
        id="task-1",
        session_id="session-control",
        kind="tool",
        description="Busy task",
        status="running",
        command=None,
        created_at="created",
    )
    client.tasks["session-control"] = [task]
    client.task_details[("session-control", "task-1")] = task
    client.skills["session-control"] = [
        SkillInfo("harmless", "Harmless", "user", "/tmp/skill")
    ]
    client.tools["session-control"] = [
        ToolInfo("search", "Search", "mcp", "server")
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    reads_and_allowed_mutations = (
        "/model",
        "/effort",
        "/plan",
        "/status",
        "/title",
        "/usage",
        "/tasks",
        "/tasks all",
        "/tasks show task-1",
        "/tasks cancel task-1",
        "/skills",
        "/mcp",
        "/title Busy Rename",
        "/secondary-model kimi-code/fast",
        "/secondary-model set kimi-code/fast Low latency tasks",
        "/effort max",
        "/model kimi-code/fast",
        "/effort off",
    )
    rejected_mutations = (
        "/plan on",
        "/skills run harmless",
        "/reload",
    )
    try:
        for command in reads_and_allowed_mutations:
            await router.handle_inbound(adapter, _message(command))
        for command in rejected_mutations:
            await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()

    assert client.profile_updates == [
        ("session-control", {"title": "Busy Rename"}),
        ("session-control", {"thinking": "max"}),
        ("session-control", {"model": "kimi-code/fast", "thinking": "off"}),
    ]
    assert client.cancelled_tasks == [("session-control", "task-1")]
    assert client.activated_skills == []
    assert client.reloads == []
    assert client.secondary_model_updates == ["kimi-code/fast"]
    assert client.secondary_model_entry_updates == [("kimi-code/fast", "Low latency tasks")]
    texts = [text for _message_ref, _conversation, text in adapter.sent]
    busy_rejections = [text for text in texts if text.startswith("Session is busy.")]
    assert len(busy_rejections) == len(rejected_mutations)


@pytest.mark.parametrize(
    ("text", "instruction"),
    [
        ("/compact", None),
        ("/compact   \n ", None),
        (
            '/compact Preserve API decisions and "Open Issues".\n保留待办事项。',
            'Preserve API decisions and "Open Issues".\n保留待办事项。',
        ),
    ],
)
async def test_compact_correlates_manual_event_and_ignores_automatic_compaction(
    tmp_path: Path,
    text: str,
    instruction: str | None,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message(text))
        )
        await _wait_for(lambda: client.compact_calls == [("session-control", instruction)])
        assert [text for _ref, _conversation, text in adapter.sent] == [
            "Compacting..."
        ]

        client.emit(
            "session-control", _event("compaction.started", trigger="auto")
        )
        client.emit(
            "session-control",
            _event(
                "compaction.completed",
                result={
                    "summary": "automatic",
                    "compactedCount": 99,
                    "tokensBefore": 999,
                    "tokensAfter": 1,
                },
            ),
        )
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert command.done()
        assert router._compaction_waiters
        assert adapter.edits == []

        client.emit(
            "session-control", _event("compaction.started", trigger="manual")
        )
        client.emit(
            "session-control",
            _event(
                "compaction.completed",
                result={
                    "summary": "manual",
                    "compactedCount": 7,
                    "tokensBefore": 12_345,
                    "tokensAfter": 2345,
                },
            ),
        )
        await command
        await _wait_for(lambda: not router._command_tasks)
    finally:
        await router.close()

    assert adapter.edits == [
        (
            adapter.sent[0][0],
            "Compaction complete: 7 prompts compacted; tokens 12345 -> 2345.",
        )
    ]
    assert len(adapter.sent) == 1


async def test_compact_resync_reports_unavailable_result_when_session_is_idle(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message("/compact"))
        )
        await _wait_for(lambda: bool(client.compact_calls))
        client.emit(
            "session-control", _event("compaction.started", trigger="manual")
        )
        router._observers["session-control"].foreground = False
        resync = _event("resync_required")
        resync["snapshot"] = {
            "turn_ids": [],
            "in_flight_turn": None,
            "messages": {"items": []},
        }
        client.emit("session-control", resync)
        await asyncio.wait_for(command, 1)
        await _wait_for(lambda: not router._command_tasks)
    finally:
        await router.close()

    assert adapter.edits == [
        (
            adapter.sent[0][0],
            "Compaction result unavailable after reconnect. Check /history.",
        )
    ]


@pytest.mark.parametrize(
    ("terminal", "expected"),
    (
        ("compaction.blocked", "blocked"),
        ("compaction.cancelled", "cancelled"),
    ),
)
async def test_compact_edits_progress_for_terminal_failures(
    tmp_path: Path, terminal: str, expected: str
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message("/compact"))
        )
        await _wait_for(lambda: bool(client.compact_calls))
        client.emit(
            "session-control", _event("compaction.started", trigger="manual")
        )
        client.emit("session-control", _event(terminal))
        await command
        await _wait_for(lambda: not router._command_tasks)
    finally:
        await router.close()

    assert len(adapter.sent) == 1
    assert len(adapter.edits) == 1
    assert adapter.edits[0][0] == adapter.sent[0][0]
    assert expected in adapter.edits[0][1]


async def test_compact_edits_progress_for_api_and_stream_failures(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.compact_error = KimiServerAPIError(40910, "No messages to compact")
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/compact"))
        client.compact_error = None
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message("/compact"))
        )
        await _wait_for(lambda: len(client.compact_calls) == 2)
        client.fail_stream("session-control", RuntimeError("socket lost"))
        await command
        await _wait_for(lambda: not router._command_tasks)
        await _wait_for(
            lambda: any(
                "event delivery stopped" in text
                for _ref, _conversation, text in adapter.final_texts
            )
        )
    finally:
        await router.close()

    assert len(adapter.sent) == 3
    assert len(adapter.edits) == 2
    assert adapter.edits[0][0] == adapter.sent[0][0]
    assert "No messages to compact" in adapter.edits[0][1]
    assert "40910" not in adapter.edits[0][1]
    assert adapter.edits[1][0] == adapter.sent[1][0]
    assert "event stream" in adapter.edits[1][1]
    assert "socket lost" not in adapter.edits[1][1]
    assert "event delivery stopped" in adapter.final_texts[0][2]
    assert "retry" in adapter.final_texts[0][2]


@pytest.mark.parametrize(
    ("terminal", "expected"),
    (
        (
            "compaction.completed",
            "Compaction complete: 7 prompts compacted; tokens 12345 -> 2345.",
        ),
        ("compaction.blocked", "Compaction failed: Kimi blocked the compaction."),
        (
            "compaction.cancelled",
            "Compaction failed: Kimi cancelled the compaction.",
        ),
    ),
)
async def test_compact_non_editable_sends_final_result_without_edits(
    tmp_path: Path, terminal: str, expected: str
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message("/compact"))
        )
        await _wait_for(lambda: bool(client.compact_calls))
        client.emit("session-control", _event("compaction.started", trigger="manual"))
        if terminal == "compaction.completed":
            client.emit(
                "session-control",
                _event(
                    terminal,
                    result={
                        "compactedCount": 7,
                        "tokensBefore": 12_345,
                        "tokensAfter": 2345,
                    },
                ),
            )
        else:
            client.emit("session-control", _event(terminal))
        await command
        await _wait_for(lambda: not router._command_tasks)
    finally:
        await router.close()

    assert adapter.edits == []
    assert [text for _ref, _conversation, text in adapter.final_texts] == [expected]
    assert adapter.final_texts[0] == adapter.sent[-1]


async def test_compact_non_editable_renders_api_and_stream_failures(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.compact_error = KimiServerAPIError(40910, "No messages to compact")
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/compact"))
        client.compact_error = None
        command = asyncio.create_task(
            router.handle_inbound(adapter, _message("/compact"))
        )
        await _wait_for(lambda: len(client.compact_calls) == 2)
        client.fail_stream("session-control", RuntimeError("socket lost"))
        await command
        await _wait_for(lambda: not router._command_tasks)
        await _wait_for(
            lambda: any(
                "event delivery stopped" in text
                for _ref, _conversation, text in adapter.final_texts
            )
        )
    finally:
        await router.close()

    assert adapter.edits == []
    replies = [text for _ref, _conversation, text in adapter.final_texts]
    assert replies[:2] == [
        "Compaction failed: No messages to compact",
        "Compaction failed: The event stream was interrupted. Check /history.",
    ]
    assert "event delivery stopped" in replies[2]
    assert "retry" in replies[2]


async def test_compact_and_undo_validate_arguments_and_busy_state(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        for command in ("/undo 0", "/undo -1", "/undo 1 2", "/undo nope", "/undo ١"):
            await router.handle_inbound(adapter, _message(command))
        await router.handle_inbound(adapter, _message("/undo"))
        await router.handle_inbound(adapter, _message("/undo 2"))

        client.sessions[0]["busy"] = True
        await router.handle_inbound(adapter, _message("/compact"))
        await router.handle_inbound(adapter, _message("/compact Preserve API decisions"))
        await router.handle_inbound(adapter, _message("/undo 3"))
    finally:
        await router.close()

    assert client.compact_calls == []
    assert client.undo_calls == [
        ("session-control", 1),
        ("session-control", 2),
    ]
    texts = [text for _ref, _conversation, text in adapter.sent]
    assert sum(text.startswith("Usage: /undo") for text in texts) == 5
    assert "Undid 1 history step." in texts
    assert "Undid 2 history steps." in texts
    assert sum(text.startswith("Session is busy.") for text in texts) == 3


def _history_snapshot(*items: dict) -> dict:
    return {"in_flight_turn": None, "messages": {"items": list(items)}}


def _history_item(role: str, text: str, *extra_parts: dict) -> dict:
    return {
        "role": role,
        "content": [{"type": "text", "text": text}, *extra_parts],
    }


async def test_history_formats_recent_messages(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    client.snapshots["session-control"] = _history_snapshot(
        _history_item("user", "first question"),
        {
            "role": "assistant",
            "content": [
                {"type": "thinking", "thinking": "secret reasoning"},
                {"type": "text", "text": "first answer"},
                {
                    "type": "tool_use",
                    "tool_call_id": "tool-1",
                    "tool_name": "Bash",
                    "input": {"command": "pwd"},
                },
            ],
        },
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_call_id": "tool-1",
                    "output": "/tmp/workspace",
                }
            ],
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "with file"},
                {"type": "image", "name": "pic.png"},
            ],
        },
        {
            "role": "assistant",
            "content": [
                {
                    "type": "tool_use",
                    "tool_call_id": "tool-2",
                    "tool_name": "ReadFile",
                    "input": {"path": "notes.txt"},
                }
            ],
        },
        _history_item("system", "compaction summary"),
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/history"))
        await router.handle_inbound(adapter, _message("/history 2"))
    finally:
        await router.close()

    full, pair = [text for _ref, _conversation, text in adapter.sent]
    assert full.startswith("**Last 4 messages:**")
    assert "[user]\nfirst question" in full
    assert "[assistant]\nfirst answer" in full
    assert "secret reasoning" not in full
    assert "tool_use" not in full
    assert "tool_result" not in full
    assert "/tmp/workspace" not in full
    assert "[attachment: pic.png]" in full
    assert "[system]\ncompaction summary" in full
    assert pair.startswith("**Last 2 messages:**")
    assert "first question" not in pair
    assert "with file" in pair
    assert "compaction summary" in pair


async def test_history_validates_arguments_and_empty_snapshot(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        invalid_commands = (
            "/history 0",
            "/history 51",
            "/history nope",
            "/history 1 2",
            "/history full full",
            "/history full 20 full",
            "/history --full",
            "/history 20 --full",
            "/history --unknown",
            "/history ١",
        )
        for command in invalid_commands:
            await router.handle_inbound(adapter, _message(command))
        assert client.snapshot_calls == []
        assert len(adapter.sent) == len(invalid_commands)
        await router.handle_inbound(adapter, _message("/history"))
        client.snapshots["session-control"] = _history_snapshot(
            {
                "role": "assistant",
                "content": [
                    {
                        "type": "tool_use",
                        "tool_call_id": "tool-1",
                        "tool_name": "Bash",
                        "input": {"command": "pwd"},
                    }
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_call_id": "tool-1",
                        "output": "/tmp/workspace",
                    }
                ],
            },
        )
        await router.handle_inbound(adapter, _message("/history full"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert all("/history" in text for text in texts[: len(invalid_commands)])
    assert texts[len(invalid_commands) :] == ["No history yet."] * 2


async def test_history_defaults_to_truncation_and_supports_full_messages(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    client.snapshots["session-control"] = _history_snapshot(
        _history_item("assistant", "y" * 600),
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/history 1"))
        await router.handle_inbound(adapter, _message("/history full 1"))
        await router.handle_inbound(adapter, _message("/history 1 full"))
        await router.handle_inbound(adapter, _message("/history full"))
    finally:
        await router.close()

    truncated, full_first, full_last, full_default = [
        text for _ref, _conversation, text in adapter.sent
    ]
    assert truncated.startswith("**Last 1 message:**")
    assert "y" * 500 + "…" in truncated
    assert "y" * 501 not in truncated
    assert full_first == full_last == full_default
    assert full_first.endswith("y" * 600)


async def test_undo_confirmation_includes_history_recap(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    long_answer = "latest answer " + "z" * 600
    client.snapshots["session-control"] = _history_snapshot(
        _history_item("user", "latest question"),
        _history_item("assistant", long_answer),
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/undo"))
    finally:
        await router.close()

    (reply,) = [text for _ref, _conversation, text in adapter.sent]
    assert reply.startswith("Undid 1 history step.")
    assert "**Last 2 messages:**" in reply
    assert "[user]\nlatest question" in reply
    assert "[assistant]\nlatest answer" in reply
    assert long_answer not in reply
    assert reply.endswith("…")


async def test_switch_confirmation_includes_history_recap(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session(
            "session-login", "Login refactor", "/tmp/login", updated_at="2026-07-01"
        ),
    ]
    client.snapshots["session-login"] = _history_snapshot(
        _history_item("user", "login question"),
        _history_item("assistant", "login answer"),
    )
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch Login refactor"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    recap = next(text for text in texts if text.startswith("Switched to **Login refactor**"))
    assert "**Last 2 messages:**" in recap
    assert "[assistant]\nlogin answer" in recap


async def test_undo_surfaces_unavailable_and_compaction_boundary_errors(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        client.undo_error = KimiServerAPIError(40911, "Nothing to undo")
        await router.handle_inbound(adapter, _message("/undo"))
        client.undo_error = KimiServerAPIError(
            40911, "Cannot undo across the compaction boundary"
        )
        await router.handle_inbound(adapter, _message("/undo 2"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any("Nothing to undo" in text for text in texts)
    assert any("compaction boundary" in text for text in texts)
    assert client.undo_calls == [
        ("session-control", 1),
        ("session-control", 2),
    ]


async def test_goal_status_reports_none_and_all_public_fields_while_busy(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/goal"))
        client.goals["session-control"] = _goal(
            completion_criterion="All checks pass",
            terminal_reason="Waiting for review",
        )
        await router.handle_inbound(adapter, _message("/goal status"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert texts[0] == "No active goal."
    status = texts[1]
    goal = client.goals["session-control"]
    for value in (goal.objective, goal.completion_criterion, goal.terminal_reason):
        assert value in status
    assert "active" in status.lower()
    for value in ("3 turns", "4200 tokens", "1 min 5 s"):
        assert value in status
    for label, values in (("Tokens", ("10000", "5800")), ("Turns", ("8", "5")), ("Time", ("2 min", "55 s"))):
        row = next(line for line in status.splitlines() if line.startswith(f"- {label}:"))
        assert all(value in row for value in values)


async def test_goal_creation_orders_public_profile_then_normal_manual_turn(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter, _message("/goal Ship the bridge")
        )
        await router.handle_inbound(
            adapter, _message("/goal replace another goal")
        )
        await router.handle_inbound(
            adapter, _message("/goal next another goal")
        )
        await router.handle_inbound(adapter, _message("/goal status report"))
        await router.handle_inbound(adapter, _message("/goal --"))
    finally:
        await router.close()

    assert client.goal_subscription_ready == [True]
    assert client.call_order == ["goal:create", "submit"]
    assert client.profile_updates == [
        ("session-control", {"goal_objective": "Ship the bridge"})
    ]
    assert client.prompts == [
        (
            "session-control",
            "Ship the bridge",
            {"permission_mode": "manual"},
        )
    ]
    texts = [text for _ref, _conversation, text in adapter.sent]
    assert sum("goal already exists" in text for text in texts) == 2
    assert any("must use /goal --" in text for text in texts)
    assert any(text == "Usage: /goal -- <objective>" for text in texts)


async def test_goal_escape_form_creates_reserved_word_objective(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter, _message("/goal -- status weekly report")
        )
    finally:
        await router.close()

    assert client.profile_updates == [
        ("session-control", {"goal_objective": "status weekly report"})
    ]
    assert client.prompts[0][1] == "status weekly report"


async def test_goal_create_and_resume_reject_while_busy(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/goal Busy objective"))
        client.goals["session-control"] = _goal(status="paused")
        await router.handle_inbound(adapter, _message("/goal resume"))
    finally:
        await router.close()

    assert client.profile_updates == []
    assert client.prompts == []
    texts = [text for _ref, _conversation, text in adapter.sent]
    assert sum(text.startswith("Session is busy.") for text in texts) == 2


async def test_goal_resume_uses_ready_stream_without_second_submit(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.goals["session-control"] = _goal(status="paused")
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    try:
        await router.handle_inbound(adapter, _message("/goal resume"))
        client.emit("session-control", _event("turn.started"))
        client.emit(
            "session-control",
            _event("assistant.delta", delta="CONTINUE", offset=0),
        )
        await _wait_for(
            lambda: any(text == "CONTINUE" for _ref, _conversation, text in adapter.sent)
        )
    finally:
        await router.close()

    assert client.goal_subscription_ready == [True]
    assert client.profile_updates == [
        ("session-control", {"goal_control": "resume"})
    ]
    assert client.prompts == []
    assert any(text == "Goal resumed." for _ref, _conversation, text in adapter.sent)


@pytest.mark.parametrize("interaction_kind", ("approval", "question"))
async def test_goal_pause_aborts_busy_turn_and_cancels_pending_interaction(
    tmp_path: Path, interaction_kind: str
) -> None:
    client = FakeKimiClient()
    if interaction_kind == "approval":
        client.approvals["session-1"] = [_approval()]
    else:
        client.questions["session-1"] = [_question_request()]
    adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        message, _conversation, prompt = adapter.interactions[0]
        client.sessions[0]["busy"] = True
        client.goals["session-1"] = _goal()

        await router.handle_inbound(adapter, _message("/mode yolo"))
        assert adapter.outcomes == []
        await router.handle_inbound(adapter, _message("/goal pause"))
        await router.handle_inbound(adapter, _message("/goal status"))
        await router.handle_interaction(
            adapter,
            _interaction(message, interaction_id=prompt.interaction_id),
        )
    finally:
        await router.close()

    assert client.aborted == ["session-1"]
    assert client.call_order[-2:] == ["abort:session-1", "goal:pause"]
    assert client.goals["session-1"].status == "paused"
    assert [outcome.state for _message_ref, outcome in adapter.outcomes] == [
        "cancelled",
        "stale",
    ]
    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(client.goals["session-1"].objective in text and "paused" in text.lower() for text in texts)


async def test_goal_cancel_keeps_origin_interaction_after_session_switch(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    origin_adapter = FakeAdapter()
    current_adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    second_workspace = tmp_path / "second"
    second_workspace.mkdir()
    try:
        await router.handle_inbound(origin_adapter, _message("run"))
        await _wait_for(lambda: len(origin_adapter.interactions) == 1)
        card, _conversation, prompt = origin_adapter.interactions[0]
        await router.handle_inbound(
            current_adapter, _message(f"/new {second_workspace}")
        )
        session_two = next(
            session for session in client.sessions if session["id"] == "session-2"
        )
        session_two["busy"] = True
        client.goals["session-2"] = _goal()

        await router.handle_inbound(current_adapter, _message("/goal cancel"))
        await router.handle_inbound(current_adapter, _message("/goal"))
        await router.handle_interaction(
            origin_adapter,
            _interaction(card, interaction_id=prompt.interaction_id),
        )
    finally:
        await router.close()

    assert client.aborted == ["session-2"]
    assert "session-2" not in client.goals
    assert [outcome.state for _ref, outcome in origin_adapter.outcomes] == [
        "stale",
        "stale",
    ]
    assert current_adapter.outcomes == []
    assert any(
        text == "No active goal."
        for _ref, _conversation, text in current_adapter.sent
    )


async def test_control_commands_require_binding_and_surface_upstream_errors(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        for command in (
            "/model",
            "/effort",
            "/plan",
            "/status",
            "/title",
            "/usage",
            "/tasks",
            "/skills",
            "/mcp",
            "/compact",
            "/undo",
            "/goal",
        ):
            await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()
    assert [text for _ref, _conversation, text in adapter.sent] == [
        "No bound session."
    ] * 12

    failing_client = FakeKimiClient()
    failing_client.sessions = [_control_session()]

    async def fail_models() -> list[ModelInfo]:
        raise KimiServerAPIError(50301, "catalog unavailable")

    failing_client.list_models = fail_models  # type: ignore[method-assign]
    failing_store = StateStore(tmp_path / "failing-state.json")
    _bind_control_session(failing_store)
    failing_adapter = FakeAdapter()
    failing_router = ChatRouter(
        failing_client,  # type: ignore[arg-type]
        state_store=failing_store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await failing_router.handle_inbound(failing_adapter, _message("/model"))
    finally:
        await failing_router.close()
    assert "catalog unavailable" in failing_adapter.sent[-1][2]


async def test_control_command_grammars_reject_extra_or_incomplete_arguments(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        for command in (
            "/status now",
            "/usage now",
            "/mcp restart",
            "/skills activate harmless",
            "/skills run",
            "/tasks show",
            "/tasks cancel",
            "/plan maybe",
        ):
            await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text == "Usage: /status" for text in texts)
    assert any(text == "Usage: /usage" for text in texts)
    assert any(text == "Usage: /mcp [servers|show <server>|restart <server>]" for text in texts)
    assert sum("Usage: /skills run" in text for text in texts) == 2
    assert sum("Usage: /tasks" in text for text in texts) == 2
    assert any("Usage: /plan" in text for text in texts)
    assert client.profile_updates == []
    assert client.activated_skills == []
    assert client.cancelled_tasks == []
    assert client.tools == {}


async def test_switched_session_profile_is_not_overridden_by_next_prompt(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    first = _control_session(model="kimi-code/k3", thinking="high")
    second = {
        "id": "session-other",
        "title": "Other session",
        "busy": False,
        "pending_interaction": "none",
        "metadata": {"cwd": "/tmp/other"},
        "agent_config": {
            "model": "kimi-code/other",
            "thinking": "low",
            "permission_mode": "auto",
            "plan_mode": True,
        },
        "usage": SessionUsage(0, 0, 0, 0, 0, 131_072),
    }
    client.sessions = [first, second]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="startup-default",
    )
    try:
        await router.handle_inbound(
            adapter, _message("/switch session-other")
        )
        await router.handle_inbound(adapter, _message("after switch"))
    finally:
        await router.close()

    assert client.prompts == [
        (
            "session-other",
            PromptContent(text="after switch"),
            {"permission_mode": "auto"},
        )
    ]
    assert second["agent_config"] == {
        "model": "kimi-code/other",
        "thinking": "low",
        "permission_mode": "auto",
        "plan_mode": True,
    }
    assert client.profile_updates == []


async def test_switch_stream_failure_is_visible_and_does_not_rebind(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        {
            "id": "session-broken",
            "title": "Broken",
            "busy": False,
            "metadata": {"cwd": "/tmp/missing"},
            "agent_config": {"permission_mode": "manual"},
        }
    ]
    client.stream_errors["session-broken"] = KimiServerAPIError(
        40409, "workspace root does not exist"
    )
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-working",
                    workspace=str(tmp_path),
                    permission_mode="manual",
                )
            }
        )
    )
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/switch session-broken"))
    finally:
        await router.close()

    texts = [text for _message, _conversation, text in adapter.sent]
    assert any(
        "Broken" in text
        and "workspace root does not exist" in text
        and "session-broken" not in text
        for text in texts
    )
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-working"


@pytest.mark.parametrize("flag", ["--env remote", "--cwd target"])
async def test_new_rejects_retired_options_even_if_a_directory_matches(
    tmp_path: Path, flag: str,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    (tmp_path / "project").mkdir()
    project = tmp_path / f"project {flag}"
    project.mkdir()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "scratch",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message(f"/new {project}"))
    finally:
        await router.close()
    assert not client.created
    assert not client.prompts


@pytest.mark.parametrize("quoted", [True, False])
async def test_new_command_uses_requested_workspace_without_forwarding(
    tmp_path: Path, quoted: bool,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    project = tmp_path / ("project --env literal" if quoted else "project")
    project.mkdir()
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "scratch",
        model="kimi-code/k3",
    )
    try:
        argument = f'"{project}"' if quoted else str(project)
        await router.handle_inbound(adapter, _message(f"/new {argument}"))
    finally:
        await router.close()

    assert client.created[0][0] == str(project.resolve())
    assert client.created[0][2] == {
        "model": "kimi-code/k3",
        "permission_mode": "manual",
        "swarm_mode": False,
    }
    assert client.prompts == []


async def test_normal_messages_request_steering_and_accept_semantic_outcomes(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.prompt_outcomes = [
        PromptOutcome.SUBMITTED,
        PromptOutcome.STEERED,
        PromptOutcome.STEERING_UNAVAILABLE,
    ]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("first"))
        await router.handle_inbound(adapter, _message("change course"))
        await router.handle_inbound(adapter, _message("race fallback"))
    finally:
        await router.close()

    assert client.call_order == ["submit", "submit", "submit"]
    assert client.prompt_deliveries == [PromptDelivery.STEER_IF_ACTIVE] * 3
    assert adapter.sent == []


@pytest.fixture
async def delivery_context(tmp_path: Path):
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "delivery-state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        yield router, client, adapter
    finally:
        await router.close()


@pytest.mark.parametrize("outcome", [PromptOutcome.BLOCKED, PromptOutcome.FAILED])
async def test_unstarted_prompt_is_reported_and_next_message_is_accepted(
    delivery_context, outcome
) -> None:
    router, client, adapter = delivery_context
    client.prompt_outcomes = [outcome]
    await router.handle_inbound(adapter, _message("unstarted"))
    assert len(adapter.final_texts) == 1
    assert "before execution" in adapter.final_texts[0][2]
    await router.handle_inbound(adapter, _message("next"))
    assert len(client.prompts) == 2
    assert len(adapter.final_texts) == 1


@pytest.mark.parametrize(
    "error",
    [
        PromptSubmissionUncertain(),
        PromptSteeringError(
            PromptSubmission("accepted-prompt", PromptOutcome.SUBMITTED),
            uncertain=False,
        ),
        PromptSteeringError(
            PromptSubmission("accepted-prompt", PromptOutcome.SUBMITTED), uncertain=True
        ),
    ],
)
async def test_delivery_failures_preserve_acceptance_and_allow_next_message(
    delivery_context, error
) -> None:
    router, client, adapter = delivery_context
    client.prompt_error = error
    await router.handle_inbound(adapter, _message("hello"))
    assert len(client.prompts) == 1
    assert len(adapter.final_texts) == 1
    text = adapter.final_texts[0][2]
    assert "/status" in text and "/history" in text
    if isinstance(error, PromptSteeringError):
        assert "submitted" in text
        assert error.submission.prompt_id not in text
    client.prompt_error = None
    await router.handle_inbound(adapter, _message("next"))
    assert len(client.prompts) == 2


async def test_session_creation_failure_is_inside_inbound_boundary(
    delivery_context,
) -> None:
    router, client, adapter = delivery_context
    client.creation_error = KimiServerOperationError("unavailable")
    await router.handle_inbound(adapter, _message("hello"))
    assert client.prompts == []
    assert router._state.bindings == {}
    assert len(adapter.final_texts) == 1
    client.creation_error = None
    await router.handle_inbound(adapter, _message("next"))
    assert len(client.prompts) == 1


@pytest.mark.parametrize(
    "error", [KimiServerProtocolError("invalid contract"), RuntimeError("bug")]
)
async def test_unexpected_delivery_failures_remain_visible(
    delivery_context, error
) -> None:
    router, client, adapter = delivery_context
    client.prompt_error = error
    with pytest.raises(type(error)) as caught:
        await router.handle_inbound(adapter, _message("hello"))
    assert caught.value is error
    assert adapter.final_texts == []


@pytest.mark.parametrize("blocked", [False, True])
async def test_goal_initial_prompt_does_not_request_steering(
    delivery_context, blocked
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    if blocked:
        client.prompt_outcomes = [PromptOutcome.BLOCKED]
    await router.handle_inbound(adapter, _message("/goal Finish the work"))
    assert client.prompt_deliveries == [
        PromptDelivery.STEER_IF_ACTIVE,
        PromptDelivery.ENQUEUE,
    ]
    assert len(client.goals) == 1
    assert len(adapter.final_texts) == int(blocked)


async def test_goal_submission_failure_preserves_and_reports_created_goal(
    delivery_context,
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    client.prompt_error = PromptSubmissionUncertain()
    await router.handle_inbound(adapter, _message("/goal Finish the work"))
    assert len(client.goals) == 1
    assert client.call_order == ["submit", "goal:create", "submit"]
    assert len(adapter.final_texts) == 1
    assert "Goal created" in adapter.final_texts[0][2]
    assert "/history" in adapter.final_texts[0][2]


@pytest.mark.parametrize("kind", ["approval", "question"])
async def test_expired_interaction_clears_pending_without_claiming_approval(
    delivery_context, kind
) -> None:
    router, client, adapter = delivery_context
    if kind == "approval":
        client.approvals["session-1"] = [_approval()]
    else:
        client.questions["session-1"] = [_question_request()]
    client.interaction_resolution = InteractionResolution.EXPIRED
    await router.handle_inbound(adapter, _message("start"))
    await _wait_for(lambda: len(adapter.interactions) == 1)
    message, _, prompt = adapter.interactions[0]
    response = (
        ApprovalResponse("approved")
        if kind == "approval"
        else QuestionResponse(
            tuple(SkippedAnswer(question.id) for question in prompt.request.questions)
        )
    )
    await router.handle_interaction(
        adapter,
        _interaction(
            message,
            interaction_id=prompt.interaction_id,
            response=response,
        ),
    )
    assert router._pending == {}
    assert len(adapter.outcomes) == 1
    assert adapter.outcomes[0][1].approval_decision is None


async def test_interaction_failure_keeps_pending_and_allows_retry(
    delivery_context,
) -> None:
    router, client, adapter = delivery_context
    client.approvals["session-1"] = [_approval()]
    await router.handle_inbound(adapter, _message("start"))
    await _wait_for(lambda: len(adapter.interactions) == 1)
    message, _, prompt = adapter.interactions[0]
    action = _interaction(
        message,
        interaction_id=prompt.interaction_id,
        response=ApprovalResponse("approved"),
    )
    client.interaction_error = KimiServerOperationError("unavailable")
    await router.handle_interaction(adapter, action)
    assert len(router._pending) == 1
    assert adapter.outcomes == []
    assert len(adapter.final_texts) == 1
    client.interaction_error = None
    await router.handle_interaction(adapter, action)
    assert router._pending == {}
    assert adapter.outcomes[0][1].approval_decision == "approved"


@pytest.mark.parametrize("platform", ["qq", "wechat"])
async def test_interaction_free_plan_mode_approves_without_platform_ui(
    tmp_path, platform
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    message = replace(
        _message("bind"), conversation=ConversationRef(platform, "bot-1", "chat-1")
    )
    router = ChatRouter(
        client,
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, message)
        await router.handle_inbound(adapter, replace(message, text="/plan on"))
        assert client.profile_updates[-1] == ("session-1", {"plan_mode": True})
        request = _exit_plan_approval(tmp_path / "plan.md")
        event = InteractionUpdate("session-1", request.id, request)
        client.emit("session-1", event)
        await _wait_for(lambda: len(client.resolved_approvals) == 1)
        await router._handle_interaction_event(router._active, event)
        await router._handle_interaction_event(
            router._active, InteractionUpdate("session-1", request.id, None, "approved")
        )
        assert client.resolved_approvals == [("session-1", request.id, "approved")]
        assert adapter.interactions == []
        assert adapter.files == []
        assert router._pending == {}
    finally:
        await router.close()


@pytest.mark.parametrize("mode", ["manual", "auto", "yolo"])
async def test_interactive_adapter_always_presents_plan_review(
    delivery_context, mode
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    await router.handle_inbound(adapter, _message(f"/mode {mode}"))
    request = _exit_plan_approval(Path("/not-a-plan.md"))
    await router._handle_interaction_event(
        router._active, InteractionUpdate("session-1", request.id, request)
    )
    assert client.resolved_approvals == []
    assert len(adapter.interactions) == 1
    assert adapter.interactions[0][2].request == request


async def test_switch_auto_approves_replayed_plan_before_binding_is_saved(
    tmp_path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    request = replace(
        _exit_plan_approval(tmp_path / "plan.md"), session_id="session-control"
    )
    client.approvals["session-control"] = [request]
    adapter = FakeAdapter(supports_interactions=False)
    store = StateStore(tmp_path / "state.json")
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch session-control"))
        assert client.resolved_approvals == [
            ("session-control", request.id, "approved")
        ]
        assert adapter.interactions == []
        assert router._pending == {}
        assert store.load().bindings["feishu:cli_bot:ou_user"].permission_mode == "auto"
    finally:
        await router.close()


@pytest.mark.parametrize("kind", ["approval", "question"])
async def test_interaction_free_policy_does_not_approve_unrelated_requests(
    delivery_context, kind
) -> None:
    router, client, adapter = delivery_context
    adapter.supports_interactions = False
    await router.handle_inbound(adapter, _message("bind"))
    request = _approval() if kind == "approval" else _question_request()
    await router._handle_interaction_event(
        router._active, InteractionUpdate("session-1", request.id, request)
    )
    assert client.resolved_approvals == []
    assert client.resolved_questions == []
    assert len(router._pending) == 1


@pytest.mark.parametrize("resolved_elsewhere", [False, True])
async def test_automatic_plan_response_failure_retries_without_replay(
    delivery_context, resolved_elsewhere
) -> None:
    router, client, adapter = delivery_context
    retry_started, retry_release = asyncio.Event(), asyncio.Event()

    async def retry_sleep(_delay):
        retry_started.set()
        await retry_release.wait()

    router._poll_sleep = retry_sleep
    adapter.supports_interactions = False
    await router.handle_inbound(adapter, _message("bind"))
    request = _exit_plan_approval(Path("/not-a-plan.md"))
    event = InteractionUpdate("session-1", request.id, request)
    client.interaction_error = KimiServerTransportError("disconnected")
    await router._handle_interaction_event(router._active, event)
    assert len(adapter.final_texts) == 1
    assert client.resolved_approvals == []
    assert adapter.interactions == []
    await retry_started.wait()
    client.interaction_error = None
    if resolved_elsewhere:
        await router._handle_interaction_event(
            router._active, InteractionUpdate("session-1", request.id, None, "approved")
        )
    retry_release.set()
    await asyncio.wait_for(router._active.interaction_retry_task, 1)
    assert client.resolved_approvals == (
        [] if resolved_elsewhere else [("session-1", request.id, "approved")]
    )


@pytest.mark.parametrize("failure", ["session", "present", "finish"])
async def test_interaction_delivery_failure_preserves_answers_and_retries(
    delivery_context, monkeypatch, failure
) -> None:
    router, client, adapter = delivery_context
    retry_started, retry_release = asyncio.Event(), asyncio.Event()

    async def retry_sleep(_delay):
        retry_started.set()
        await retry_release.wait()

    router._poll_sleep = retry_sleep
    await router.handle_inbound(adapter, _message("bind"))
    active = router._active
    request = _approval()
    event = InteractionUpdate("session-1", request.id, request)
    if failure == "finish":
        await router._handle_interaction_event(active, event)
        event = InteractionUpdate("session-1", request.id, None, "approved")
        adapter.finish_error = RuntimeError("card update failed")
    elif failure == "present":
        adapter.interaction_error = RuntimeError("card delivery failed")
    else:
        get_session = client.get_session

        async def failing_lookup(_session_id):
            raise KimiServerTransportError("session lookup failed")

        monkeypatch.setattr(client, "get_session", failing_lookup)
    client.emit("session-1", event)
    await asyncio.wait_for(retry_started.wait(), 1)
    client.emit(
        "session-1", _event("assistant.delta", delta="answer survives", offset=0)
    )
    await _wait_for(lambda: active.render.text == "answer survives")
    assert not active.task.done()
    adapter.interaction_error = adapter.finish_error = None
    if failure == "session":
        monkeypatch.setattr(client, "get_session", get_session)
    retry_release.set()
    await asyncio.wait_for(active.interaction_retry_task, 1)
    assert len(adapter.interactions) == 1
    assert len(adapter.outcomes) == (1 if failure == "finish" else 0)
    assert bool(router._pending) == (failure != "finish")


async def test_closing_stream_cancels_interaction_retry(delivery_context) -> None:
    router, client, adapter = delivery_context
    adapter.supports_interactions = False
    await router.handle_inbound(adapter, _message("bind"))
    client.interaction_error = KimiServerTransportError("offline")
    request = _exit_plan_approval(Path("/plan.md"))
    await router._handle_interaction_event(
        router._active, InteractionUpdate("session-1", request.id, request)
    )
    retry = router._active.interaction_retry_task
    await router.close()
    assert retry.cancelled()
    assert client.resolved_approvals == []


@pytest.mark.parametrize("kind", ["approval", "question"])
async def test_reconnect_reconciles_pending_and_resolved_cards(
    delivery_context, kind
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    request = _approval() if kind == "approval" else _question_request()
    event = InteractionUpdate("session-1", request.id, request)
    active = router._active
    await router._handle_interaction_event(active, event)
    original = next(iter(router._pending.values()))
    await router._handle_interaction_event(
        active, InteractionSnapshot("session-1", frozenset({request.id}))
    )
    await router._handle_interaction_event(active, event)
    assert list(router._pending.values()) == [original]
    assert len(adapter.interactions) == 1
    await router._handle_interaction_event(
        active, InteractionSnapshot("session-1", frozenset())
    )
    await router._handle_interaction_event(active, event)
    assert router._pending == {}
    assert len(adapter.interactions) == 1
    assert adapter.outcomes[0][1].state == "stale"
    assert original.timeout_task.cancelled()


async def test_external_resolution_advances_queue_and_stale_click_does_not_submit(
    delivery_context,
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    first, second = _approval(), _question_request()
    active = router._active
    for request in (first, second):
        await router._handle_interaction_event(
            active, InteractionUpdate("session-1", request.id, request)
        )
    assert len(adapter.interactions) == 1
    message, _, prompt = adapter.interactions[0]
    await router._handle_interaction_event(
        active, InteractionUpdate("session-1", first.id, None, "approved")
    )
    assert adapter.outcomes[0][1].approval_decision == "approved"
    assert len(adapter.interactions) == 2
    assert adapter.interactions[1][2].request == second
    await router.handle_interaction(
        adapter,
        _interaction(
            message,
            interaction_id=prompt.interaction_id,
            response=ApprovalResponse("approved"),
        ),
    )
    assert client.resolved_approvals == []
    assert next(iter(router._pending.values())).request_id == second.id


async def test_user_resolution_followed_by_ended_event_finishes_once(
    delivery_context,
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    request = _approval()
    await router._handle_interaction_event(
        router._active, InteractionUpdate("session-1", request.id, request)
    )
    message, _, prompt = adapter.interactions[0]
    await router.handle_interaction(
        adapter,
        _interaction(
            message,
            interaction_id=prompt.interaction_id,
            response=ApprovalResponse("approved"),
        ),
    )
    await router._handle_interaction_event(
        router._active, InteractionUpdate("session-1", request.id, None, "approved")
    )
    assert client.resolved_approvals == [("session-1", request.id, "approved")]
    assert len(adapter.outcomes) == 1
    assert router._pending == {}
    assert router._active.handled_interactions == set()


@pytest.mark.parametrize("kind", ["approval", "question"])
async def test_timeout_failure_keeps_interaction_available_for_user(
    delivery_context,
    kind,
) -> None:
    router, client, adapter = delivery_context
    release_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await release_timeout.wait()

    router._interaction_sleep = timeout_sleep
    if kind == "approval":
        client.approvals["session-1"] = [_approval()]
        response = ApprovalResponse("approved")
    else:
        client.questions["session-1"] = [_question_request()]
        response = QuestionResponse((SkippedAnswer("q1"),))
    await router.handle_inbound(adapter, _message("start"))
    await _wait_for(lambda: len(adapter.interactions) == 1)
    pending = next(iter(router._pending.values()))
    assert pending.timeout_task is not None
    client.interaction_error = KimiServerOperationError("unavailable")
    release_timeout.set()
    await pending.timeout_task
    assert list(router._pending.values()) == [pending]
    assert adapter.outcomes == []
    assert len(adapter.final_texts) == 1
    client.interaction_error = None
    message, _, prompt = adapter.interactions[0]
    await router.handle_interaction(
        adapter,
        _interaction(
            message,
            interaction_id=prompt.interaction_id,
            response=response,
        ),
    )
    assert router._pending == {}
    assert len(adapter.outcomes) == 1


async def test_approval_interaction_resolves_and_rejects_wrong_actor(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("run a command"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        message, conversation, prompt = adapter.interactions[0]
        assert conversation == _message("").conversation
        assert isinstance(prompt, ApprovalPrompt)
        assert prompt.request == _approval()
        assert prompt.session_title == "run a command"
        assert prompt.workspace == str((tmp_path / "workspace").resolve())

        await router.handle_interaction(
            adapter,
            _interaction(
                message,
                user_id="ou_other",
                interaction_id=prompt.interaction_id,
                response=ApprovalResponse("approved"),
            ),
        )
        assert client.resolved_approvals == []
        await router.handle_interaction(
            adapter,
            _interaction(
                message,
                interaction_id=prompt.interaction_id,
                response=ApprovalResponse("approved"),
            ),
        )
    finally:
        await router.close()

    assert client.resolved_approvals == [("session-1", "approval-1", "approved")]
    assert len(adapter.outcomes) == 1
    assert adapter.outcomes[0][0] == message
    assert adapter.outcomes[0][1].state == "completed"
    assert adapter.outcomes[0][1].approval_decision == "approved"
    assert len(adapter.sent) == 1
    assert adapter.sent[0][1] == message.conversation


def _exit_plan_approval(plan_path: Path) -> ApprovalRequest:
    return ApprovalRequest(
        id="approval-1",
        session_id="session-1",
        tool_name="ExitPlanMode",
        action="Presenting plan and exiting plan mode",
        input_display={"path": str(plan_path)},
    )


def _write_plan(home: Path, content: str) -> Path:
    plan = (
        home
        / ".kimi-code"
        / "sessions"
        / "wd_project_abcd1234"
        / "session_1"
        / "agents"
        / "main"
        / "plans"
        / "plan.md"
    )
    plan.parent.mkdir(parents=True, exist_ok=True)
    plan.write_bytes(content.encode("utf-8"))
    return plan


async def test_exit_plan_approval_includes_plan_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    plan = _write_plan(home, "# Plan\n\nDo the thing.\n")
    client = FakeKimiClient()
    client.plan_documents["approval-1"] = PlanDocument("plan.md", "# Plan\n\nDo the thing.\n")
    client.approvals["session-1"] = [_exit_plan_approval(plan)]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
    finally:
        await router.close()

    prompt = adapter.interactions[0][2]
    assert isinstance(prompt, ApprovalPrompt)
    assert prompt.plan_preview == "# Plan\n\nDo the thing.\n"
    assert adapter.files == []


async def test_exit_plan_approval_truncated_preview_sends_full_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    content = "x" * 5000
    plan = _write_plan(home, content)
    client = FakeKimiClient()
    client.plan_documents["approval-1"] = PlanDocument("plan.md", content)
    client.approvals["session-1"] = [_exit_plan_approval(plan)]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
    finally:
        await router.close()

    prompt = adapter.interactions[0][2]
    assert isinstance(prompt, ApprovalPrompt)
    assert prompt.plan_preview is not None
    assert prompt.plan_preview.startswith("x" * 100)
    assert len(prompt.plan_preview) < len(content)
    assert "truncated" in prompt.plan_preview
    assert [item[2] for item in adapter.files] == [
        OutboundFile("plan.md", content.encode(), "text/markdown")
    ]


async def test_exit_plan_approval_ignores_path_outside_kimi_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    outside = tmp_path / "not-a-plan.md"
    outside.write_text("secret", encoding="utf-8")
    client = FakeKimiClient()
    client.approvals["session-1"] = [_exit_plan_approval(outside)]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
    finally:
        await router.close()

    prompt = adapter.interactions[0][2]
    assert isinstance(prompt, ApprovalPrompt)
    assert prompt.plan_preview is None
    assert adapter.files == []


async def test_non_exit_plan_approval_does_not_read_plan_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    plan = _write_plan(home, "# Plan\n")
    request = ApprovalRequest(
        id="approval-1",
        session_id="session-1",
        tool_name="WriteFile",
        action="Write file",
        input_display={"path": str(plan)},
    )
    client = FakeKimiClient()
    client.approvals["session-1"] = [request]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
    finally:
        await router.close()

    prompt = adapter.interactions[0][2]
    assert isinstance(prompt, ApprovalPrompt)
    assert prompt.plan_preview is None
    assert adapter.files == []


async def test_question_option_and_free_text_paths(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.questions["session-1"] = [_question_request()]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("ask me"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        first_message, _conversation, first_prompt = adapter.interactions[0]
        assert isinstance(first_prompt, QuestionPrompt)
        assert first_prompt.request.questions[0].header == "Choice"
        assert first_prompt.request.questions[0].text == "Pick one"
        await router.handle_interaction(
            adapter,
            _interaction(
                first_message,
                interaction_id=first_prompt.interaction_id,
                response=QuestionResponse(
                    (SingleChoiceAnswer("q1", "one"),)
                ),
            ),
        )

        client.questions["session-1"] = [_question_request("question-2")]
        assert router._active is not None
        request = client.questions["session-1"][0]
        await router._handle_interaction_event(
            router._active, InteractionUpdate("session-1", request.id, request)
        )
        second_message, _conversation, second_prompt = adapter.interactions[1]
        assert isinstance(second_prompt, QuestionPrompt)
        await router.handle_interaction(
            adapter,
            _interaction(
                second_message,
                interaction_id=second_prompt.interaction_id,
                response=QuestionResponse((OtherAnswer("q1", "custom"),)),
            ),
        )

        client.questions["session-1"] = [_question_request("question-3")]
        request = client.questions["session-1"][0]
        await router._handle_interaction_event(
            router._active, InteractionUpdate("session-1", request.id, request)
        )
        third_message, _conversation, third_prompt = adapter.interactions[2]
        assert isinstance(third_prompt, QuestionPrompt)
        await router.handle_interaction(
            adapter,
            _interaction(
                third_message,
                interaction_id=third_prompt.interaction_id,
                response=QuestionResponse((SkippedAnswer("q1"),)),
            ),
        )
    finally:
        await router.close()

    assert client.resolved_questions == [
        (
            "session-1",
            "question-1",
            (SingleChoiceAnswer("q1", "one"),),
        ),
        (
            "session-1",
            "question-2",
            (OtherAnswer("q1", "custom"),),
        ),
        (
            "session-1",
            "question-3",
            (SkippedAnswer("q1"),),
        ),
    ]


async def test_multi_question_form_maps_all_answer_shapes(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    request = QuestionRequest(
        id="question-many",
        session_id="session-1",
        questions=(
            Question(
                id="single",
                text="One?",
                options=(
                    QuestionOption("a", "A"),
                    QuestionOption("b", "B"),
                ),
            ),
            Question(
                id="multi",
                text="Many?",
                options=(
                    QuestionOption("x", "X"),
                    QuestionOption("y", "Y"),
                ),
                multi_select=True,
                allow_other=True,
            ),
            Question(
                id="multi-only",
                text="More?",
                options=(
                    QuestionOption("left", "Left"),
                    QuestionOption("right", "Right"),
                ),
                multi_select=True,
            ),
        ),
    )
    client.questions["session-1"] = [request]
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("ask many"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        message, _conversation, prompt = adapter.interactions[0]
        assert isinstance(prompt, QuestionPrompt)
        await router.handle_interaction(
            adapter,
            _interaction(
                message,
                interaction_id=prompt.interaction_id,
                response=QuestionResponse(
                    (
                        SkippedAnswer("single"),
                        MultipleChoiceWithOtherAnswer(
                            "multi", ("x",), "custom"
                        ),
                        MultipleChoiceAnswer(
                            "multi-only", ("left", "right")
                        ),
                    )
                ),
            ),
        )
    finally:
        await router.close()

    assert client.resolved_questions[-1][2] == (
        SkippedAnswer("single"),
        MultipleChoiceWithOtherAnswer("multi", ("x",), "custom"),
        MultipleChoiceAnswer("multi-only", ("left", "right")),
    )


async def test_stop_cancels_pending_approval_and_makes_callback_stale(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        message, _conversation, prompt = adapter.interactions[0]

        await router.handle_inbound(adapter, _message("/stop"))
        await router.handle_interaction(
            adapter,
            _interaction(
                message,
                interaction_id=prompt.interaction_id,
                response=ApprovalResponse("approved"),
            ),
        )
    finally:
        await router.close()

    assert client.stopped == ["session-1"]
    assert client.resolved_approvals == []
    assert [outcome.state for _message, outcome in adapter.outcomes] == [
        "cancelled",
        "stale",
    ]
    assert any(text == "Stopped." for _ref, _conversation, text in adapter.sent)


async def test_busy_reload_keeps_pending_interaction_answerable(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        client.sessions[0]["busy"] = True
        message, _conversation, prompt = adapter.interactions[0]
        await router.handle_inbound(adapter, _message("/reload"))
        assert adapter.outcomes == []
        await router.handle_interaction(
            adapter,
            _interaction(
                message,
                interaction_id=prompt.interaction_id,
                response=ApprovalResponse("approved"),
            ),
        )
    finally:
        await router.close()

    assert client.reloads == []
    assert client.resolved_approvals == [("session-1", "approval-1", "approved")]
    assert [outcome.state for _message, outcome in adapter.outcomes] == ["completed"]


async def test_reload_server_rejection_preserves_tracked_compaction(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.reload_error = KimiServerAPIError(40901, "Compaction is running")
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.bindings["feishu:cli_bot:ou_reload"] = state.bindings["feishu:cli_bot:ou_user"]
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        compact = asyncio.create_task(router.handle_inbound(adapter, _message("/compact")))
        await _wait_for(lambda: client.compact_calls == [("session-control", None)])
        active = router._active
        await router.handle_inbound(
            adapter, _message("/reload", user_id="ou_reload", conversation_id="oc_reload")
        )
        assert not router._compaction_waiters["session-control"].future.done()
        assert router._active is active
        assert "session-control" in router._compaction_waiters
        assert len(adapter.sent) == 2
        assert "Compaction is running" in adapter.sent[-1][2]
        client.emit("session-control", _event("compaction.started", trigger="manual"))
        client.emit(
            "session-control",
            _event("compaction.completed", result={
                "compactedCount": 7, "tokensBefore": 12345, "tokensAfter": 2345,
            }),
        )
        await asyncio.wait_for(compact, timeout=1)
        await _wait_for(lambda: not router._command_tasks)
    finally:
        await router.close()

    assert client.reloads == ["session-control"]
    assert len(adapter.edits) == 1
    assert client.stopped == []


async def test_stop_cancels_pending_question_without_dismissing_it(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.questions["session-1"] = [_question_request()]
    adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("ask"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        await router.handle_inbound(adapter, _message("/stop"))
    finally:
        await router.close()

    assert client.stopped == ["session-1"]
    assert client.resolved_questions == []
    assert client.dismissed_questions == []
    assert adapter.outcomes[-1][1].state == "cancelled"


@pytest.mark.parametrize("session_wide", [False, True])
async def test_unsuccessful_abort_preserves_pending_and_queued_interactions(
    delivery_context, session_wide
) -> None:
    router, client, adapter = delivery_context
    await router.handle_inbound(adapter, _message("bind"))
    client.abort_result = client.stop_result = False
    first, second = _approval(), _question_request()
    active = router._active
    for request in (first, second):
        await router._handle_interaction_event(
            active, InteractionUpdate("session-1", request.id, request)
        )
    original = next(iter(router._pending.values()))
    assert await router._cancel_active_work(
        active.conversation_key,
        "session-1",
        detail="Stopped",
        session_wide=session_wide,
    ) == (False, False)
    await router._handle_interaction_event(
        active, InteractionSnapshot("session-1", frozenset({first.id, second.id}))
    )
    assert list(router._pending.values()) == [original]
    assert adapter.outcomes == []
    await router.handle_interaction(
        adapter,
        _interaction(
            original.message,
            interaction_id=original.interaction_id,
            response=ApprovalResponse("approved"),
        ),
    )
    assert adapter.interactions[-1][2].request == second


async def test_stop_keeps_off_session_pending_interaction_after_binding_changes(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    never_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await never_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    new_workspace = tmp_path / "new-workspace"
    new_workspace.mkdir()
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        await router.handle_inbound(
            adapter, _message(f"/new {new_workspace}")
        )
        await router.handle_inbound(adapter, _message("/stop"))
    finally:
        await router.close()

    assert client.stopped == ["session-2"]
    assert adapter.outcomes[-1][1].state == "stale"


async def test_approval_timeout_auto_rejects_and_finishes_interaction(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    release_timeout = asyncio.Event()
    delays: list[float] = []

    async def timeout_sleep(delay: float) -> None:
        delays.append(delay)
        await release_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_timeout_seconds=12,
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("run"))
        await _wait_for(lambda: len(adapter.interactions) == 1 and bool(delays))
        release_timeout.set()
        await _wait_for(lambda: bool(client.resolved_approvals))
    finally:
        await router.close()

    assert delays == [12]
    assert client.resolved_approvals == [("session-1", "approval-1", "rejected")]
    assert adapter.outcomes[0][1].state == "timed_out"
    assert adapter.sent == []


async def test_question_timeout_dismisses_request(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.questions["session-1"] = [_question_request()]
    adapter = FakeAdapter()
    release_timeout = asyncio.Event()

    async def timeout_sleep(_delay: float) -> None:
        await release_timeout.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        interaction_sleep=timeout_sleep,
    )
    try:
        await router.handle_inbound(adapter, _message("ask"))
        await _wait_for(lambda: len(adapter.interactions) == 1)
        release_timeout.set()
        await _wait_for(lambda: bool(client.dismissed_questions))
    finally:
        await router.close()

    assert client.dismissed_questions == [("session-1", "question-1")]
    assert adapter.sent == []


async def test_stale_interaction_after_restart_is_explained_without_api_call(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )

    stale_message = MessageRef(_message("").conversation, "card-from-old-run")
    await router.handle_interaction(adapter, _interaction(stale_message))
    await router.close()

    assert client.resolved_approvals == []
    assert client.resolved_questions == []
    assert adapter.outcomes[0][0] == stale_message
    assert adapter.outcomes[0][1].state == "stale"
    assert len(adapter.sent) == 1


async def test_supported_native_media_uses_prompt_media_while_files_use_inbox(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    workspace = tmp_path / "workspace"
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    images = (
        InboundImage(b"one", "image/png", "one.png"),
        InboundImage(b"two", "image/jpeg", "two.jpg"),
    )
    videos = (
        InboundVideo(b"video", "video/mp4", "clip.mp4"),
    )
    files = (
        InboundFile(b"first", "../notes.txt", "text/plain"),
        InboundFile(b"second", "notes.txt", "text/plain"),
    )
    try:
        await router.handle_inbound(
            adapter,
            _message(
                "inspect these",
                images=images,
                videos=videos,
                files=files,
            ),
        )
    finally:
        await router.close()

    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.media == (
        PromptMedia("image", b"one", "one.png", "image/png"),
        PromptMedia("image", b"two", "two.jpg", "image/jpeg"),
        PromptMedia("video", b"video", "clip.mp4", "video/mp4"),
    )
    first_path = workspace / ".kimi-bridge-inbox" / "notes.txt"
    second_path = workspace / ".kimi-bridge-inbox" / "notes-1.txt"
    assert content.text is not None
    assert str(first_path.resolve()) in content.text
    assert str(second_path.resolve()) in content.text
    assert first_path.read_bytes() == b"first"
    assert second_path.read_bytes() == b"second"


async def test_unsupported_native_media_falls_back_to_inbox_by_capability(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.session_model = replace(
        client.session_model,
        capabilities=(),
    )
    adapter = FakeAdapter()
    workspace = tmp_path / "workspace"
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=workspace,
        model="kimi-code/k3",
    )

    try:
        await router.handle_inbound(
            adapter,
            _message(
                "inspect these",
                images=(InboundImage(b"image", "image/png", "photo.png"),),
                videos=(InboundVideo(b"video", "video/mp4", "clip.mp4"),),
                files=(
                    InboundFile(
                        b"generic-image",
                        "attached.png",
                        "image/png",
                    ),
                ),
            ),
        )
    finally:
        await router.close()

    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.media == ()
    image_path = workspace / ".kimi-bridge-inbox" / "photo.png"
    video_path = workspace / ".kimi-bridge-inbox" / "clip.mp4"
    generic_path = workspace / ".kimi-bridge-inbox" / "attached.png"
    assert content.text is not None
    assert str(image_path.resolve()) in content.text
    assert str(video_path.resolve()) in content.text
    assert str(generic_path.resolve()) in content.text
    assert image_path.read_bytes() == b"image"
    assert video_path.read_bytes() == b"video"
    assert generic_path.read_bytes() == b"generic-image"


async def test_prompt_upload_transport_failure_is_reported_without_escaping(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.prompt_error = KimiServerTransportError(
        "kimi server POST /files failed: ReadError"
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )

    try:
        await router.handle_inbound(
            adapter,
            _message(
                "inspect this",
                images=(InboundImage(b"large-image", "image/png"),),
            ),
        )
        client.prompt_error = None
        await router.handle_inbound(adapter, _message("continue"))
    finally:
        await router.close()

    assert len(client.prompts) == 2
    assert len(adapter.sent) == 1
    assert adapter.final_texts == adapter.sent
    assert "Could not reach Kimi Code" in adapter.sent[0][2]
    assert "POST /files" not in adapter.sent[0][2]


async def test_files_send_dispatches_one_file_with_workspace_resolution_and_mime(
    tmp_path: Path,
) -> None:
    from test_workspace_files import FileClient

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    text_file = workspace / "notes.txt"
    text_file.write_bytes(b"hello")
    unknown_file = workspace / "payload.unknown-extension"
    unknown_file.write_bytes(b"opaque")
    client = FileClient(workspace)
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-busy",
                    workspace=str(workspace),
                )
            }
        )
    )
    client.sessions = [
        {
            "id": "session-busy",
            "title": "Busy",
            "busy": True,
            "metadata": {"cwd": str(workspace)},
            "agent_config": {"permission_mode": "manual"},
        }
    ]
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/files send notes.txt"))
        await router.handle_inbound(
            adapter, _message(f"/files send {unknown_file.resolve()}")
        )
    finally:
        await router.close()

    assert [item[2] for item in adapter.files] == [
        OutboundFile("notes.txt", b"hello", "text/plain"),
        OutboundFile(
            "payload.unknown-extension",
            b"opaque",
            "application/octet-stream",
        ),
    ]
    assert client.prompts == []


async def test_files_send_rejects_invalid_and_escaping_paths(tmp_path: Path) -> None:
    from test_workspace_files import FileClient

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "directory").mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    try:
        (workspace / "escape.txt").symlink_to(outside)
    except OSError:
        pytest.skip("symlink creation is not permitted here")
    (workspace / "first.txt").write_text("one", encoding="utf-8")
    (workspace / "second.txt").write_text("two", encoding="utf-8")
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-1",
                    workspace=str(workspace),
                )
            }
        )
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        FileClient(workspace),
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    try:
        for command in (
            "/files send",
            "/files send missing.txt",
            "/files send directory",
            f"/files send {outside}",
            "/files send escape.txt",
            "/files send *.txt",
            "/files send first.txt second.txt",
        ):
            await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()

    assert adapter.files == []
    replies = [text for _message_ref, _conversation, text in adapter.sent]
    assert replies[0] == "Usage: /files send <n|path>"
    assert any("file missing" in reply for reply in replies)
    assert any("directory" in reply for reply in replies)
    assert len(replies) == 7
    assert all("41304" not in reply for reply in replies)


def test_expand_fullwidth_tilde_helper(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kimi_bridge.router.files import _expand_fullwidth_tilde

    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    existing = tmp_path / "real"
    existing.mkdir()
    # The literal candidate wins even when the argument starts with ～.
    assert _expand_fullwidth_tilde(existing, "～/real") is existing
    # A missing candidate retries the leading ～ as ~.
    assert _expand_fullwidth_tilde(tmp_path / "missing", "～/real") == home / "real"
    assert _expand_fullwidth_tilde(tmp_path / "missing", "～") == home
    assert _expand_fullwidth_tilde(
        tmp_path / "missing", f"～{os.sep}real"
    ) == home / "real"
    # Without a fullwidth tilde prefix the candidate is returned unchanged.
    missing = tmp_path / "plain"
    assert _expand_fullwidth_tilde(missing, "~/plain") == missing
    # A ～ that is not the whole argument or followed by "/" is left alone.
    assert _expand_fullwidth_tilde(missing, "～plain") == missing


async def test_new_expands_fullwidth_tilde_when_literal_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    project = home / "project"
    project.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "scratch",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/new ～/project"))
    finally:
        await router.close()

    assert client.created[0][0] == str(project.resolve())


async def test_new_fullwidth_tilde_missing_everywhere_reports_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    adapter = FakeAdapter()
    router = ChatRouter(
        FakeKimiClient(),  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "scratch",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/new ～/missing"))
    finally:
        await router.close()

    replies = [text for _message_ref, _conversation, text in adapter.sent]
    assert replies == [
        f"workspace is not a directory: {(home / 'missing').resolve()}"
    ]


async def test_files_send_expands_fullwidth_tilde_inside_home_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from test_workspace_files import FileClient

    workspace = tmp_path / "home"
    workspace.mkdir()
    (workspace / "notes.txt").write_text("hello", encoding="utf-8")
    monkeypatch.setenv("HOME", str(workspace))
    monkeypatch.setenv("USERPROFILE", str(workspace))
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-1",
                    workspace=str(workspace),
                )
            }
        )
    )
    adapter = FakeAdapter()
    router = ChatRouter(
        FileClient(workspace),
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/files send ～/notes.txt"))
        await router.handle_inbound(adapter, _message("/files send ～/missing.txt"))
    finally:
        await router.close()

    assert [item[2] for item in adapter.files] == [
        OutboundFile("notes.txt", b"hello", "text/plain")
    ]
    assert [text for _ref, _conversation, text in adapter.sent] == [
        "Command failed: file missing"
    ]


async def test_files_send_surfaces_platform_error_without_kimi_relabeling(
    tmp_path: Path,
) -> None:
    from test_workspace_files import FileClient

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    (workspace / "large.bin").write_bytes(b"large")
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-1",
                    workspace=str(workspace),
                )
            }
        )
    )
    adapter = FakeAdapter()
    adapter.file_error = RuntimeError("platform size limit")
    router = ChatRouter(
        FileClient(workspace),
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/files send large.bin"))
    finally:
        await router.close()

    assert "Could not send the file" in adapter.sent[-1][2]
    assert "platform size limit" not in adapter.sent[-1][2]
    assert "Command failed" not in adapter.sent[-1][2]


async def test_delta_throttle_final_edit_and_router_chunking(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(message_limit=4)
    conversation = _message("").conversation
    release_flush = asyncio.Event()
    delays: list[float] = []
    now = [100.0]

    async def controlled_sleep(delay: float) -> None:
        delays.append(delay)
        await release_flush.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        edit_throttle_seconds=1.5,
        first_flush_min_chars=0,
        sleep=controlled_sleep,
        clock=lambda: now[0],
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit("session-1", _event("turn.started"))
        client.emit("session-1", _event("assistant.delta", delta="abc", offset=0))
        await _wait_for(lambda: len(adapter.sent) == 1)
        assert adapter.sent[0][2] == "abc"

        client.emit("session-1", _event("assistant.delta", delta="def", offset=3))
        await _wait_for(lambda: bool(delays))
        assert adapter.edits == []
        assert len(adapter.sent) == 1

        release_flush.set()
        await _wait_for(lambda: len(adapter.sent) == 2 and bool(adapter.edits))
        assert adapter.edits == [
            (MessageRef(conversation, "message-1"), "abcd")
        ]
        assert adapter.sent[1][2] == "ef"

        client.snapshots["session-1"] = {
            "in_flight_turn": None,
            "messages": {
                "items": [
                    {
                        "role": "assistant",
                        "content": [{"type": "text", "text": "abcdefgh"}],
                    }
                ]
            },
        }
        client.emit("session-1", _event("turn.ended", reason="completed"))
        await _wait_for(
            lambda: (MessageRef(conversation, "message-2"), "efgh")
            in adapter.edits
        )
    finally:
        await router.close()

    assert delays == pytest.approx([1.5])
    assert adapter.sent == [
        (MessageRef(conversation, "message-1"), conversation, "abc"),
        (MessageRef(conversation, "message-2"), conversation, "ef"),
    ]
    assert adapter.edits[-1] == (
        MessageRef(conversation, "message-2"),
        "efgh",
    )


async def test_first_answer_flush_waits_for_min_chars(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    delays: list[float] = []
    now = [100.0]

    async def controlled_sleep(delay: float) -> None:
        delays.append(delay)
        await asyncio.Event().wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        first_flush_min_chars=6,
        sleep=controlled_sleep,
        clock=lambda: now[0],
    )
    conversation = _message("").conversation
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit("session-1", _event("turn.started"))
        # A long thinking phase before the first answer delta must not
        # expire the opening-chunk hold: the backstop deadline is armed
        # lazily by the first sub-threshold delta, not at turn.started.
        now[0] += 60.0
        client.emit("session-1", _event("assistant.delta", delta="abc", offset=0))
        await _wait_for(lambda: bool(delays))
        assert adapter.sent == []

        # Crossing the character threshold flushes the merged opening chunk
        # immediately and cancels the backstop.
        client.emit("session-1", _event("assistant.delta", delta="def", offset=3))
        await _wait_for(lambda: len(adapter.sent) == 1)
    finally:
        await router.close()

    assert delays == pytest.approx([15.0])
    assert adapter.sent == [
        (MessageRef(conversation, "message-1"), conversation, "abcdef")
    ]


async def test_first_answer_flush_backstop_releases_short_opening_chunk(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    release_flush = asyncio.Event()
    delays: list[float] = []

    async def controlled_sleep(delay: float) -> None:
        delays.append(delay)
        await release_flush.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        first_flush_max_delay_seconds=5.0,
        sleep=controlled_sleep,
    )
    conversation = _message("").conversation
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit("session-1", _event("turn.started"))
        client.emit("session-1", _event("assistant.delta", delta="abc", offset=0))
        await _wait_for(lambda: bool(delays))
        assert adapter.sent == []

        release_flush.set()
        await _wait_for(lambda: len(adapter.sent) == 1)
    finally:
        await router.close()

    assert delays == pytest.approx([5.0])
    assert adapter.sent == [
        (MessageRef(conversation, "message-1"), conversation, "abc")
    ]


async def test_first_flush_min_chars_must_be_non_negative(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="first_flush_min_chars"):
        ChatRouter(
            FakeKimiClient(),  # type: ignore[arg-type]
            state_store=StateStore(tmp_path / "state.json"),
            default_workspace=tmp_path / "workspace",
            model="kimi-code/k3",
            first_flush_min_chars=-1,
        )


async def test_first_flush_max_delay_must_be_non_negative(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="first_flush_max_delay_seconds"):
        ChatRouter(
            FakeKimiClient(),  # type: ignore[arg-type]
            state_store=StateStore(tmp_path / "state.json"),
            default_workspace=tmp_path / "workspace",
            model="kimi-code/k3",
            first_flush_max_delay_seconds=-1,
        )


async def test_feishu_edit_budget_uses_adaptive_intervals_and_stops_at_limit(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    delays: list[float] = []
    now = [100.0]

    async def advancing_sleep(delay: float) -> None:
        delays.append(delay)
        now[0] += delay

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        edit_throttle_seconds=1.0,
        first_flush_min_chars=0,
        max_output_seconds=77.0,
        sleep=advancing_sleep,
        clock=lambda: now[0],
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(conversation_key, _event("turn.started"))
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="0", offset=0),
        )
        for edit_number in range(1, 21):
            await router.dispatch_event(
                conversation_key,
                _event(
                    "assistant.delta",
                    delta=str(edit_number % 10),
                    offset=edit_number,
                ),
            )
            await _wait_for(lambda: len(adapter.edits) == edit_number)

        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="x", offset=21),
        )
        await asyncio.sleep(0)
    finally:
        await router.close()

    assert delays == [1.0] * 15 + [2.0, 4.0, 8.0, 16.0, 32.0]
    assert len(adapter.edits) == 20
    assert (
        sum(
            "reached its 20-edit limit" in record.message
            for record in caplog.records
        )
        == 1
    )


async def test_platform_edit_failure_does_not_stop_event_stream(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    class FailingOnceAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.attempts = 0

        async def edit_text(self, message: MessageRef, text: str) -> None:
            self.attempts += 1
            if self.attempts == 1:
                raise RuntimeError("edit unavailable")
            await super().edit_text(message, text)

    client = FakeKimiClient()
    adapter = FailingOnceAdapter()
    now = [100.0]
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        edit_throttle_seconds=1.0,
        first_flush_min_chars=0,
        clock=lambda: now[0],
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit("session-1", _event("turn.started"))
        client.emit(
            "session-1", _event("assistant.delta", delta="a", offset=0)
        )
        await _wait_for(lambda: len(adapter.sent) == 1)

        now[0] += 1.0
        client.emit(
            "session-1", _event("assistant.delta", delta="b", offset=1)
        )
        await _wait_for(lambda: adapter.attempts == 1)

        now[0] += 1.0
        client.emit(
            "session-1", _event("assistant.delta", delta="c", offset=2)
        )
        await _wait_for(
            lambda: adapter.edits == [(adapter.sent[0][0], "abc")]
        )
    finally:
        await router.close()

    assert "keeping the Kimi event stream active" in caplog.text
    assert "kimi event stream stopped unexpectedly" not in caplog.text


async def test_turn_end_keeps_longer_stream_until_prompt_completion(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", turnId=7),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="first", offset=0),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta=" plus remainder", offset=5),
        )

        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=12,
            turn_id=7,
            prompt_id="prompt-1",
            text="first",
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=12, turnId=7, reason="completed"),
        )

        answer_ref = adapter.sent[0][0]
        assert adapter.edits == [(answer_ref, "first plus remainder")]

        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=13,
                promptId="another-prompt",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
        assert client.snapshot_calls == ["session-1"]

        client.snapshots["session-1"] = _completed_snapshot(
            seq=14,
            prompt_id="prompt-1",
            text="first plus remainder",
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=14,
                promptId="prompt-1",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == ["first"]
    assert adapter.edits == [(answer_ref, "first plus remainder")]
    assert client.snapshot_calls == ["session-1", "session-1"]


@pytest.mark.parametrize("supports_edits", [True, False])
async def test_runtime_failure_follows_partial_answer_once_and_allows_follow_up(
    tmp_path: Path, supports_edits: bool
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=supports_edits)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    conversation_key = "feishu:cli_bot:ou_user"
    runtime_error = {
        "code": "provider.rate_limit",
        "message": "The provider rate limit was reached",
        "retryable": True,
    }
    try:
        await router.handle_inbound(adapter, _message("first request"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", seq=1, turnId=7),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", seq=2, delta="partial answer", offset=0),
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=3,
            turn_id=7,
            prompt_id="prompt-1",
            text="partial answer",
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "turn.ended",
                seq=3,
                turnId=7,
                reason="failed",
                error=runtime_error,
            ),
        )
        await router.dispatch_event(
            conversation_key,
            _event("error", seq=4, **runtime_error),
        )
        client.snapshots["session-1"] = _completed_snapshot(
            seq=5,
            prompt_id="prompt-1",
            text="partial answer",
        )
        await router.dispatch_event(
            conversation_key,
            _event("prompt.completed", seq=5, promptId="prompt-1"),
        )

        texts = [text for _ref, _conversation, text in adapter.sent]
        notices = [text for text in texts if text.startswith("Kimi runtime error")]
        assert texts[0] == "partial answer"
        assert len(notices) == 1
        assert texts.index(notices[0]) > texts.index("partial answer")
        assert "provider.rate_limit" in notices[0]
        assert "The provider rate limit was reached" in notices[0]
        assert "retry" in notices[0].lower()

        await router.handle_inbound(adapter, _message("try again"))
        assert [prompt[1] for prompt in client.prompts] == [
            PromptContent(text="first request"),
            PromptContent(text="try again"),
        ]
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", seq=6, turnId=8),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", seq=7, delta="healthy response", offset=0),
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=8,
            turn_id=8,
            prompt_id="prompt-2",
            text="healthy response",
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=8, turnId=8, reason="completed"),
        )
        client.snapshots["session-1"] = _completed_snapshot(
            seq=9,
            prompt_id="prompt-2",
            text="healthy response",
        )
        await router.dispatch_event(
            conversation_key,
            _event("prompt.completed", seq=9, promptId="prompt-2"),
        )
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert "healthy response" in texts
    assert len([text for text in texts if text.startswith("Kimi runtime error")]) == 1


async def test_session_warning_is_visible_without_stopping_the_stream(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        active = router._active
        assert active is not None
        await router.dispatch_event(
            conversation_key,
            _event(
                "warning",
                seq=1,
                code="agents-md-oversized",
                message="Part of AGENTS.md was omitted",
            ),
        )

        assert active.task is not None
        assert not active.task.done()
    finally:
        await router.close()

    assert adapter.final_texts == []
    assert len(adapter.notice_texts) == 1
    warning = adapter.notice_texts[0][2]
    assert warning.startswith("Kimi warning")
    assert "agents-md-oversized" in warning
    assert "Part of AGENTS.md was omitted" in warning


async def test_resync_flushes_queued_runtime_failure_without_prompt_completion(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", seq=1, turnId=7),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", seq=2, delta="partial answer", offset=0),
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=3,
            turn_id=7,
            prompt_id="prompt-1",
            text="partial answer",
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "turn.ended",
                seq=3,
                turnId=7,
                reason="failed",
                error={
                    "code": "provider.rate_limit",
                    "message": "The provider rate limit was reached",
                    "retryable": True,
                },
            ),
        )

        await router.dispatch_event(
            conversation_key,
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": _completed_snapshot(
                    seq=4,
                    prompt_id="prompt-1",
                    text="partial answer",
                ),
            },
        )

        active = router._active
        assert active is not None
        assert active.pending_finalization is None
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert texts[0] == "partial answer"
    assert len([text for text in texts if text.startswith("Kimi runtime error")]) == 1


async def test_turn_end_does_not_replace_stream_with_uncorrelated_history(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", turnId=8),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="current answer", offset=0),
        )
        client.snapshots["session-1"] = _completed_snapshot(
            seq=20,
            prompt_id="previous-prompt",
            text="previous answer",
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=20, turnId=8, reason="completed"),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "current answer"
    ]
    assert adapter.edits == []


async def test_prompt_completion_retries_and_repairs_a_missing_delta(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    poll_delays: list[float] = []

    async def record_poll(delay: float) -> None:
        poll_delays.append(delay)

    client.snapshot_sequences["session-1"] = [
        _in_flight_snapshot(
            seq=20,
            turn_id=8,
            prompt_id="prompt-1",
            text="first",
        ),
        _in_flight_snapshot(
            seq=21,
            turn_id=8,
            prompt_id="prompt-1",
            text="first",
        ),
        _completed_snapshot(
            seq=22,
            prompt_id="prompt-1",
            text="first plus repaired",
        ),
    ]
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        poll_sleep=record_poll,
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", turnId=8),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="first", offset=0),
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=20, turnId=8, reason="completed"),
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=22,
                promptId="prompt-1",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    answer_ref = adapter.sent[0][0]
    assert adapter.edits == [(answer_ref, "first plus repaired")]
    assert client.snapshot_calls == ["session-1"] * 3
    assert poll_delays == [0.05]


async def test_late_prompt_completion_does_not_edit_a_new_turn(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            _event("turn.started", turnId=9),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="old", offset=0),
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=30,
            turn_id=9,
            prompt_id="prompt-1",
            text="old",
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=30, turnId=9, reason="completed"),
        )

        await router.dispatch_event(
            conversation_key,
            _event("turn.started", turnId=10),
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="new", offset=0),
        )
        client.snapshots["session-1"] = _completed_snapshot(
            seq=32,
            prompt_id="prompt-1",
            text="old finalized",
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=32,
                promptId="prompt-1",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == ["old", "new"]
    assert adapter.edits == []
    assert client.snapshot_calls == ["session-1"]


async def test_text_after_tool_call_starts_a_new_message(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("start"))
        await router.dispatch_event(conversation_key, _event("turn.started"))
        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=1)
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="FIRST_TEXT", offset=0),
        )
        await router.dispatch_event(
            conversation_key,
            _event("tool.call.started", toolCallId="tool-1", name="Bash"),
        )
        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=2)
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="SECOND_TEXT", offset=0),
        )
        client.snapshots["session-1"] = {
            "in_flight_turn": None,
            "messages": {
                "items": [
                    {
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": "FIRST_TEXT"},
                            {
                                "type": "tool_use",
                                "tool_call_id": "tool-1",
                                "tool_name": "Bash",
                                "input": {"command": "pwd"},
                            },
                        ],
                    },
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_call_id": "tool-1",
                                "output": "/tmp/workspace",
                            }
                        ],
                    },
                    {
                        "role": "assistant",
                        "content": [
                            {"type": "text", "text": "SECOND_TEXT"}
                        ],
                    },
                ]
            },
        }
        await router.dispatch_event(
            conversation_key, _event("turn.ended", reason="completed")
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "FIRST_TEXT",
        "SECOND_TEXT",
    ]
    assert adapter.edits == []


async def test_resync_snapshot_rebuilds_in_flight_stream(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(message_limit=4)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit(
            "session-1",
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "in_flight_turn": {"assistant_text": "abcdefghi"},
                    "messages": {"items": []},
                },
            },
        )
        await _wait_for(lambda: len(adapter.sent) == 3)
    finally:
        await router.close()

    assert [text for _message, _conversation, text in adapter.sent] == [
        "abcd",
        "efgh",
        "i",
    ]


@pytest.mark.parametrize("step", [0, 1, 7])
async def test_deferred_resync_preserves_the_prefix_at_the_next_step(
    tmp_path: Path, step: int
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key,
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "in_flight_turn": {
                        "turn_id": 1,
                        "step": step,
                        "assistant_text": "existing ",
                    },
                    "messages": {"items": []},
                },
            },
        )
        await router.dispatch_event(
            conversation_key, _event("assistant.delta", delta="suffix")
        )
        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=step + 1)
        )
        assert [text for _, _, text in adapter.sent] == ["existing suffix"]
        assert adapter.edits == []
    finally:
        await router.close()


@pytest.mark.parametrize("corrected", ["right", ""])
async def test_deferred_correction_replaces_the_current_step(
    tmp_path: Path, corrected: str
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(key, _event("turn.started", turnId=1))
        await router.dispatch_event(key, _event("assistant.delta", delta="wrong"))
        await router.dispatch_event(
            key,
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "turn_ids": [1],
                    "in_flight_turn": {
                        "turn_id": 1,
                        "step": 1,
                        "assistant_text": corrected,
                    },
                    "messages": {"items": []},
                },
            },
        )
        await router.dispatch_event(key, _event("turn.step.started", step=2))
        assert [text for _, _, text in adapter.sent] == (
            [corrected] if corrected else []
        )
    finally:
        await router.close()


async def test_resync_removal_discards_the_deleted_turn_buffer(tmp_path: Path) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(key, _event("turn.started", turnId=1))
        await router.dispatch_event(key, _event("assistant.delta", delta="deleted"))
        await router.dispatch_event(
            key,
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "turn_ids": [],
                    "in_flight_turn": None,
                    "messages": {"items": []},
                },
            },
        )
        await router.dispatch_event(key, _event("turn.step.started", step=2))
        assert adapter.sent == []
    finally:
        await router.close()


async def test_render_thinking_is_default_off_persisted_and_idempotent(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("start"))
        await router.handle_inbound(adapter, _message("/render-thinking"))
        client.snapshots["session-1"] = {
            "in_flight_turn": {
                "assistant_text": "",
                "thinking_text": "draft",
            },
            "messages": {"items": []},
        }
        await router.handle_inbound(adapter, _message("/render-thinking on"))
        await router.handle_inbound(adapter, _message("/render-thinking on"))
        await router.handle_inbound(adapter, _message("/render-thinking off"))
        await router.handle_inbound(adapter, _message("/render-thinking off"))
        await router.handle_inbound(adapter, _message("/render-thinking on"))
        next_workspace = tmp_path / "next-workspace"
        next_workspace.mkdir()
        await router.handle_inbound(
            adapter, _message(f"/new {next_workspace}")
        )
    finally:
        await router.close()

    replies = [text for _ref, _conversation, text in adapter.sent]
    assert "Thinking rendering: off" in replies
    assert "Thinking rendering: on" in replies
    assert "Thinking rendering already: on" in replies
    assert "Thinking rendering: off" in replies
    assert "Thinking rendering already: off" in replies
    assert replies.count("Thinking\n\ndraft") == 1
    assert store.load().bindings["feishu:cli_bot:ou_user"].render_thinking

    restored_adapter = FakeAdapter()
    restored = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await restored.handle_inbound(
            restored_adapter, _message("/render-thinking")
        )
    finally:
        await restored.close()
    assert restored_adapter.sent[-1][2] == "Thinking rendering: on"


async def test_thinking_backfill_has_independent_throttle_and_disable_freezes(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    release_flush = asyncio.Event()
    delays: list[float] = []
    now = [100.0]

    async def controlled_sleep(delay: float) -> None:
        delays.append(delay)
        await release_flush.wait()

    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        edit_throttle_seconds=1.5,
        first_flush_min_chars=0,
        sleep=controlled_sleep,
        clock=lambda: now[0],
    )
    try:
        await router.handle_inbound(adapter, _message("start"))
        await router.dispatch_event(
            "feishu:cli_bot:ou_user", _event("turn.started")
        )
        client.snapshots["session-1"] = {
            "in_flight_turn": {
                "assistant_text": "",
                "thinking_text": "draft",
            },
            "messages": {"items": []},
        }
        await router.handle_inbound(adapter, _message("/render-thinking on"))
        thinking_ref = next(
            ref for ref, _conversation, text in adapter.sent
            if text == "Thinking\n\ndraft"
        )

        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("assistant.delta", delta="A", offset=0),
        )
        answer_ref = next(
            ref for ref, _conversation, text in adapter.sent if text == "A"
        )
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("thinking.delta", delta=" more", offset=5),
        )
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("assistant.delta", delta="B", offset=1),
        )
        await _wait_for(lambda: len(delays) == 2)

        await router.handle_inbound(adapter, _message("/render-thinking off"))
        release_flush.set()
        await _wait_for(lambda: (answer_ref, "AB") in adapter.edits)
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("thinking.delta", delta=" ignored", offset=10),
        )
        now[0] = 102.0
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("assistant.delta", delta="C", offset=2),
        )
    finally:
        release_flush.set()
        await router.close()

    assert all(ref != thinking_ref for ref, _text in adapter.edits)
    assert (answer_ref, "ABC") in adapter.edits
    assert adapter.sent.count(
        (thinking_ref, _message("").conversation, "Thinking\n\ndraft")
    ) == 1


async def test_thinking_retry_resync_final_flush_chunk_growth_and_turn_reset(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    workspace = tmp_path / "workspace"
    store = StateStore(tmp_path / "state.json")
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-restored",
                    workspace=str(workspace),
                    render_thinking=True,
                )
            }
        )
    )
    client.sessions = [
        {
            "id": "session-restored",
            "title": "Restored",
            "busy": True,
            "metadata": {"cwd": str(workspace)},
            "agent_config": {"permission_mode": "manual"},
        }
    ]
    adapter = FakeAdapter(message_limit=12)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
        first_flush_min_chars=0,
    )
    try:
        await router.handle_inbound(adapter, _message("continue"))
        await router.dispatch_event(
            "feishu:cli_bot:ou_user", _event("turn.started")
        )
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("thinking.delta", delta="abcdef", offset=0),
        )
        original_messages = [item[0] for item in adapter.sent]
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("thinking.delta", delta="abcdef", offset=0),
        )
        assert adapter.edits == []

        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "in_flight_turn": {
                        "assistant_text": "",
                        "thinking_text": "abcdefghij",
                    },
                    "messages": {"items": []},
                },
            },
        )
        client.snapshots["session-restored"] = {
            "in_flight_turn": None,
            "messages": {
                "items": [
                    {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "abcdefghijklmnop"},
                            {"type": "text", "text": "answer"},
                        ],
                    }
                ]
            },
        }
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("turn.ended", reason="completed"),
        )
        completed_count = len(adapter.sent)
        assert any(text == "answer" for _ref, _conversation, text in adapter.sent)

        await router.dispatch_event(
            "feishu:cli_bot:ou_user", _event("turn.started")
        )
        await router.dispatch_event(
            "feishu:cli_bot:ou_user",
            _event("thinking.delta", delta="new", offset=0),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent[:2]] == [
        "Thinking\n\nab",
        "cdef",
    ]
    assert len(adapter.sent) > completed_count
    assert all(ref in original_messages for ref, _text in adapter.edits)
    assert [text for _ref, _conversation, text in adapter.sent[-2:]] == [
        "Thinking\n\nne",
        "w",
    ]


async def test_deferred_empty_finalization_is_once_and_non_final_is_noop(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
        active = router._active
        assert active is not None

        await router._flush(active, active.render)
        assert adapter.final_texts == []

        await router._flush(active, active.render, final=True)
        await router._flush(active, active.render, final=True)
    finally:
        await router.close()

    assert adapter.edits == []
    assert [text for _ref, _conversation, text in adapter.final_texts] == [""]


async def test_deferred_rendering_batches_by_step_boundary_without_edits(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=1)
        )
        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=1)
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="step one", offset=0),
        )
        assert adapter.sent == []

        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=2)
        )
        assert [text for _ref, _conversation, text in adapter.sent] == ["step one"]

        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="step two", offset=0),
        )
        assert len(adapter.sent) == 1

        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=5, turn_id=1, prompt_id="prompt-1", text="step two"
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=5, turnId=1, reason="completed"),
        )
        assert len(adapter.sent) == 1

        client.snapshots["session-1"] = _completed_snapshot(
            seq=6, prompt_id="prompt-1", text="step two"
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=6,
                promptId="prompt-1",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "step one",
        "step two",
    ]
    assert adapter.final_texts == [adapter.sent[-1]]
    assert adapter.edits == []


async def test_deferred_rendering_flushes_reconciled_text_at_turn_end(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=3)
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="partial", offset=0),
        )
        assert adapter.sent == []

        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=9, turn_id=3, prompt_id="prompt-9", text="partial"
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=9, turnId=3, reason="completed"),
        )
        assert adapter.sent == []

        client.snapshots["session-1"] = _completed_snapshot(
            seq=10, prompt_id="prompt-9", text="partial answer, corrected"
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=10,
                promptId="prompt-9",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "partial answer, corrected"
    ]
    assert adapter.edits == []


async def test_deferred_rendering_falls_back_to_provisional_buffer(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        poll_sleep=_no_op_sleep,
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=4)
        )
        await router.dispatch_event(
            conversation_key,
            _event("assistant.delta", delta="never confirmed", offset=0),
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=1, turn_id=4, prompt_id="prompt-x", text="never confirmed"
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=1, turnId=4, reason="completed"),
        )
        assert adapter.sent == []

        # The final snapshot never reports the matching prompt as complete.
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=2,
                promptId="prompt-x",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "never confirmed"
    ]
    assert adapter.edits == []


async def test_deferred_rendering_reemits_corrected_non_append_snapshot(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_edits=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=1)
        )
        snapshot = _in_flight_snapshot(
            seq=1,
            turn_id=1,
            prompt_id="prompt-1",
            text="",
        )
        snapshot["in_flight_turn"]["thinking_text"] = "draft"
        client.snapshots["session-1"] = snapshot
        await router.handle_inbound(adapter, _message("/render-thinking on"))

        await router.dispatch_event(
            conversation_key,
            {
                "type": "resync_required",
                "payload": {"type": "resync_required"},
                "snapshot": {
                    "in_flight_turn": {
                        "turn_id": 1,
                        "assistant_text": "",
                        "thinking_text": "revised",
                    },
                    "messages": {"items": []},
                },
            },
        )
        await router.dispatch_event(
            conversation_key, _event("turn.step.started", step=2)
        )
    finally:
        await router.close()

    thinking_messages = [
        text
        for _ref, _conversation, text in adapter.sent
        if text.startswith("Thinking\n\n")
    ]
    assert thinking_messages == [
        "Thinking\n\ndraft",
        "Thinking\n\nrevised",
    ]


async def test_deferred_send_failure_retries_only_unsent_chunks(
    tmp_path: Path,
) -> None:
    class FailingSecondSendAdapter(FakeAdapter):
        def __init__(self) -> None:
            super().__init__(message_limit=4, supports_edits=False)
            self.attempts = 0

        async def send_text(
            self, conversation: ConversationRef, text: str
        ) -> MessageRef:
            self.attempts += 1
            if self.attempts == 2:
                raise RuntimeError("send unavailable")
            return await super().send_text(conversation, text)

    client = FakeKimiClient()
    adapter = FailingSecondSendAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    conversation_key = "feishu:cli_bot:ou_user"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=1)
        )
        client.snapshots["session-1"] = _in_flight_snapshot(
            seq=1,
            turn_id=1,
            prompt_id="prompt-1",
            text="abcdefghij",
        )
        await router.dispatch_event(
            conversation_key,
            _event("turn.ended", seq=1, turnId=1, reason="completed"),
        )
        client.snapshots["session-1"] = _completed_snapshot(
            seq=2,
            prompt_id="prompt-1",
            text="abcdefghij",
        )
        await router.dispatch_event(
            conversation_key,
            _event(
                "prompt.completed",
                seq=2,
                promptId="prompt-1",
                finishedAt="2026-07-23T00:00:00Z",
            ),
        )
        assert [text for _ref, _conversation, text in adapter.sent] == ["abcd"]

        await router.dispatch_event(
            conversation_key, _event("turn.started", turnId=2)
        )
    finally:
        await router.close()

    assert [text for _ref, _conversation, text in adapter.sent] == [
        "abcd",
        "efgh",
        "ij",
    ]


async def _no_op_sleep(_delay: float) -> None:
    return


async def test_mode_command_rejected_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/mode manual"))
    finally:
        await router.close()

    assert client.profile_updates == []
    assert len(adapter.sent) == 1
    assert "auto" in adapter.sent[0][2].lower()


async def test_render_thinking_on_rejected_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/render-thinking on"))
    finally:
        await router.close()

    assert len(adapter.sent) == 1
    assert "off" in adapter.sent[0][2].lower()
    assert not router._state.bindings


async def test_render_thinking_off_is_still_a_noop_success_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
        await router.handle_inbound(adapter, _message("/render-thinking off"))
    finally:
        await router.close()

    assert adapter.sent[-1][2] == "Thinking rendering already: off"


async def test_new_session_forces_auto_mode_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
    finally:
        await router.close()

    assert client.created[0][2] == {
        "model": "kimi-code/k3",
        "permission_mode": "auto",
        "swarm_mode": False,
    }
    binding = router._state.bindings["feishu:cli_bot:ou_user"]
    assert binding.permission_mode == "auto"
    assert binding.render_thinking is False


async def test_existing_binding_is_coerced_to_auto_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(supports_interactions=False)
    store = StateStore(tmp_path / "state.json")
    client.sessions = [
        {
            "id": "session-existing",
            "title": "Existing",
            "busy": False,
            "metadata": {"cwd": str(tmp_path / "workspace")},
            "agent_config": {
                "model": "kimi-code/k3",
                "thinking": "xhigh",
                "permission_mode": "manual",
            },
        }
    ]
    store.save(
        BridgeState(
            bindings={
                "feishu:cli_bot:ou_user": ConversationBinding(
                    session_id="session-existing",
                    workspace=str(tmp_path / "workspace"),
                    permission_mode="manual",
                    render_thinking=True,
                )
            }
        )
    )
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("hello"))
    finally:
        await router.close()

    binding = router._state.bindings["feishu:cli_bot:ou_user"]
    assert binding.permission_mode == "auto"
    assert binding.render_thinking is False
    assert binding.session_id == "session-existing"
    assert client.profile_updates == [
        ("session-existing", {"permission_mode": "auto"})
    ]
    assert client.sessions[0]["agent_config"]["thinking"] == "xhigh"
    reloaded = StateStore(tmp_path / "state.json").load()
    assert reloaded.bindings["feishu:cli_bot:ou_user"].permission_mode == "auto"


async def test_switch_coerces_server_profile_for_interaction_less_adapter(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        {
            "id": "session-manual",
            "title": "Manual",
            "busy": False,
            "metadata": {"cwd": str(tmp_path / "workspace")},
            "agent_config": {
                "model": "kimi-code/k3",
                "permission_mode": "manual",
            },
        }
    ]
    adapter = FakeAdapter(supports_interactions=False)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(
            adapter, _message("/switch session-manual")
        )
    finally:
        await router.close()

    binding = router._state.bindings["feishu:cli_bot:ou_user"]
    assert binding.permission_mode == "auto"
    assert client.profile_updates == [
        ("session-manual", {"permission_mode": "auto"})
    ]
    assert client.sessions[0]["agent_config"]["permission_mode"] == "auto"


def _event(
    event_type: str,
    *,
    delta: str | None = None,
    offset: int | None = None,
    seq: int | None = None,
    **payload_fields: Any,
) -> dict[str, Any]:
    payload: dict[str, Any] = {"type": event_type}
    if delta is not None:
        payload["delta"] = delta
    payload.update(payload_fields)
    event: dict[str, Any] = {"type": event_type, "payload": payload}
    if offset is not None:
        event["offset"] = offset
    if seq is not None:
        event["seq"] = seq
    return event


def _in_flight_snapshot(
    *,
    seq: int,
    turn_id: int,
    prompt_id: str,
    text: str,
) -> dict[str, Any]:
    return {
        "as_of_seq": seq,
        "in_flight_turn": {
            "turn_id": turn_id,
            "current_prompt_id": prompt_id,
            "assistant_text": text,
            "thinking_text": "",
            "running_tools": [],
        },
        "messages": {"items": []},
    }


def _completed_snapshot(
    *,
    seq: int,
    prompt_id: str,
    text: str,
) -> dict[str, Any]:
    return {
        "as_of_seq": seq,
        "in_flight_turn": None,
        "messages": {
            "items": [
                {
                    "role": "assistant",
                    "prompt_id": prompt_id,
                    "content": [{"type": "text", "text": text}],
                }
            ]
        },
    }


async def _wait_for(predicate: Any) -> None:
    for _ in range(200):
        if predicate():
            return
        await asyncio.sleep(0)
    raise AssertionError("condition did not become true")


async def test_per_command_help_details_and_fallbacks(tmp_path: Path) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(message_limit=4000)
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/help"))
        await router.handle_inbound(adapter, _message("/goal ?"))
        await router.handle_inbound(adapter, _message("/tasks show ?"))
        await router.handle_inbound(adapter, _message("/tasks bogus ?"))
        await router.handle_inbound(adapter, _message("/sessions search help"))
        await router.handle_inbound(adapter, _message("/bogus ?"))
    finally:
        await router.close()

    texts = [text for _message, _conversation, text in adapter.sent]
    index = next(text for text in texts if text.startswith("**Commands**"))
    assert "(details:" not in index
    goal_details = [text for text in texts if text == COMMAND_HELP["/goal"].details]
    assert len(goal_details) == 1
    assert "/goal -- <objective>" in goal_details[0]
    assert "/goal -- status of the migration" in goal_details[0]
    show_details = next(
        text for text in texts if text == COMMAND_HELP["/tasks show"].details
    )
    assert "8 KiB" in show_details
    task_fallbacks = [text for text in texts if text == COMMAND_HELP["/tasks"].details]
    assert len(task_fallbacks) == 1  # unregistered sub-form falls back to /tasks
    # `help` is not a help token: the keyword reaches the search handler.
    assert not any(
        text.startswith("**/sessions search <keyword>**") for text in texts
    )
    assert any(text == "Unknown command: /bogus\nUse /help." for text in texts)
    assert client.prompts == []


def test_help_resolver_preserves_free_form_arguments() -> None:
    assert command_help_details("/goal", "help") is None
    assert command_help_details("/title", "hello help") is None
    assert command_help_details("/title", "hello ?") is None
    assert command_help_details("/goal", "-- help") is None
    assert command_help_details("/goal", "-- ?") is None
    assert command_help_details("/goal", "-- status ?") is None
    assert command_help_details("/mode", "yolo ?") is None
    assert command_help_details("/new", "/tmp/dir ?") is None
    for action in ("show", "send", "search", "changes", "diff"):
        assert command_help_details("/files", action + " ?") == COMMAND_HELP[f"/files {action}"].details
        assert command_help_details("/files", action + "   ?") == COMMAND_HELP[f"/files {action}"].details
    assert command_help_details("/files", "folder name ?") is None
    assert command_help_details("/files", "show file name ?") is None
    assert command_help_details("/workspace", "add ?") == COMMAND_HELP["/workspace add"].details
    assert command_help_details("/workspace", "add folder name ?") is None
    assert (
        command_help_details("/sessions", "search help") is None
    )
    assert (
        command_help_details("/goal", "status ?")
        == COMMAND_HELP["/goal status"].details
    )
    assert command_help_details("/tasks", "bogus ?") == COMMAND_HELP["/tasks"].details


async def test_help_tokens_do_not_hijack_free_form_arguments(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/title hello help"))
        await router.handle_inbound(adapter, _message("/goal -- help"))
    finally:
        await router.close()

    assert client.profile_updates == [
        ("session-control", {"title": "hello help"}),
        ("session-control", {"goal_objective": "help"}),
    ]
    assert client.prompts[0][1] == "help"


def _discovery_session(
    session_id: str,
    title: str,
    cwd: str,
    *,
    busy: bool = False,
    updated_at: str = "",
) -> dict[str, Any]:
    return {
        "id": session_id,
        "title": title,
        "busy": busy,
        "metadata": {"cwd": cwd},
        "agent_config": {"model": "kimi-code/k3", "permission_mode": "manual"},
        "updated_at": updated_at,
    }


def _discovery_router(
    client: FakeKimiClient,
    store: StateStore,
    workspace: Path,
    *,
    session_list_limit: int = 10,
) -> ChatRouter:
    return ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=workspace,
        model="kimi-code/k3",
        session_list_limit=session_list_limit,
    )


async def test_switch_by_exact_title_or_id(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session(
            "session-login", "Login refactor", "/tmp/login", updated_at="2026-07-01"
        ),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch LOGIN refactor"))
        await router.handle_inbound(adapter, _message("/switch session-control"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text == "Switched to **Login refactor**" for text in texts)
    assert any(text == "Switched to **Control session**" for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-control"


async def test_switch_by_ambiguous_title_offers_numbered_candidates(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session(
            "session-dup-old", "Duplicate", "/tmp/old", updated_at="2026-01-01"
        ),
        _discovery_session(
            "session-dup-new",
            "duplicate",
            "/tmp/new",
            busy=True,
            updated_at="2026-06-01",
        ),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch duplicate"))
        await router.handle_inbound(adapter, _message("/switch 1"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    candidates = next(
        text for text in texts if text.startswith("Multiple sessions match")
    )
    assert candidates.index("/tmp/new") < candidates.index("/tmp/old")
    assert "session-dup-new" not in candidates and "session-dup-old" not in candidates
    assert any(text == "Switched to **duplicate**" for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-dup-new"


async def test_switch_by_title_detects_ambiguity_below_display_limit(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session(
            "session-dup-old", "Duplicate", "/tmp/old", updated_at="2026-01-01"
        ),
        _discovery_session(
            "session-dup-new", "Duplicate", "/tmp/new", updated_at="2026-06-01"
        ),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path, session_list_limit=1)
    try:
        await router.handle_inbound(adapter, _message("/switch duplicate"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text.startswith("Multiple sessions match") for text in texts)
    assert not any(text.startswith("Switched to") for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-control"


async def test_switch_decimal_selector_never_matches_title(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session("session-one", "1", "/tmp/one", updated_at="2026-06-01"),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch 1"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text == "Session not found: 1" for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-control"


async def test_switch_by_title_dedupes_busy_state_flip(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    flipped = _discovery_session(
        "session-flip", "Flipping", "/tmp/flip", updated_at="2026-06-01"
    )
    client.sessions = [
        _control_session(),
        flipped,
        {**flipped, "busy": True},
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch flipping"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert not any(text.startswith("Multiple sessions match") for text in texts)
    assert any(text == "Switched to **Flipping**" for text in texts)


async def test_switch_by_unknown_title_reports_not_found(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path)
    try:
        await router.handle_inbound(adapter, _message("/switch nope"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text == "Session not found: nope" for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-control"


async def test_sessions_search_matches_title_and_workspace_across_pages(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _control_session(),
        _discovery_session(
            "session-alpha", "Alpha project", "/tmp/alpha", updated_at="2026-03-01"
        ),
        _discovery_session(
            "session-login", "Beta", "/tmp/login-page", updated_at="2026-05-01"
        ),
        _discovery_session(
            "session-gamma",
            "Gamma",
            "/tmp/gamma",
            busy=True,
            updated_at="2026-04-01",
        ),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path, session_list_limit=1)
    client.list_page_size = 1
    try:
        await router.handle_inbound(adapter, _message("/sessions search"))
        await router.handle_inbound(adapter, _message("/sessions search gamma"))
        await router.handle_inbound(adapter, _message("/sessions search alpha"))
        await router.handle_inbound(adapter, _message("/switch 1"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    assert any(text == "Usage: /sessions search <keyword>" for text in texts)
    gamma = next(text for text in texts if "Gamma" in text and "1. " in text)
    assert "/tmp/gamma" in gamma and "session-gamma" not in gamma
    alpha = next(
        text for text in texts if "Alpha project" in text and "1. " in text
    )
    assert "Alpha project" in alpha and "Beta" not in alpha and "session-alpha" not in alpha
    # A page size of 1 forces paging deep enough to reach every session.
    assert any(call.get("before_id") == "session-control" for call in client.list_calls)
    assert any(text == "Switched to **Alpha project**" for text in texts)
    binding = store.load().bindings["feishu:cli_bot:ou_user"]
    assert binding.session_id == "session-alpha"


async def test_sessions_list_respects_configured_limit(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [
        _discovery_session(
            "session-login", "Beta", "/tmp/login", updated_at="2026-05-01"
        ),
        _discovery_session(
            "session-alpha", "Alpha", "/tmp/alpha", updated_at="2026-03-01"
        ),
        _control_session(),
    ]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = _discovery_router(client, store, tmp_path, session_list_limit=2)
    try:
        await router.handle_inbound(adapter, _message("/sessions"))
    finally:
        await router.close()

    texts = [text for _ref, _conversation, text in adapter.sent]
    listing = next(text for text in texts if "1. " in text)
    assert "Beta" in listing and "Alpha" in listing
    assert "Control session" not in listing
    assert "session-alpha" not in listing and "session-login" not in listing


# --- inbound voice layering -------------------------------------------------


class FakeTranscriber:
    def __init__(self, results: dict[bytes, str] | None = None) -> None:
        self.results = results if results is not None else {}
        self.calls: list[bytes] = []

    async def transcribe(self, audio: InboundAudio) -> str:
        self.calls.append(audio.data)
        return self.results.get(audio.data, "")


def _voice_router(
    client: FakeKimiClient,
    tmp_path: Path,
    *,
    transcriber: FakeTranscriber | None = None,
) -> ChatRouter:
    return ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        transcriber=transcriber,
    )


def _voice_message(
    *,
    text: str = "",
    transcript: str | None = "platform words",
    data: bytes = b"VOICE",
) -> InboundMessage:
    conversation = ConversationRef("feishu", "cli_bot", "oc_direct")
    return InboundMessage(
        conversation=conversation,
        actor=ActorRef("ou_user"),
        text=text,
        timestamp=1.0,
        message_id="om_inbound",
        audios=(
            InboundAudio(data, "audio/wav", "voice.wav", transcript=transcript),
        ),
    )


async def test_configured_asr_wins_over_platform_transcript(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    transcriber = FakeTranscriber({b"VOICE": "asr words"})
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path, transcriber=transcriber)
    try:
        await router.handle_inbound(adapter, _voice_message())
    finally:
        await router.close()

    assert transcriber.calls == [b"VOICE"]
    assert adapter.transcribed_audio == []
    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == "[语音转写] asr words"
    assert "platform words" not in content.text
    assert content.media == ()


async def test_audio_message_with_command_text_is_submitted_as_a_prompt(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    transcriber = FakeTranscriber({b"VOICE": "asr words"})
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path, transcriber=transcriber)
    try:
        await router.handle_inbound(adapter, _voice_message(text="/status"))
    finally:
        await router.close()

    assert len(client.prompts) == 1
    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == "/status\n\n[语音转写] asr words"
    assert adapter.sent == []


async def test_platform_transcript_survives_missing_audio_bytes(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    transcriber = FakeTranscriber()
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path, transcriber=transcriber)
    try:
        await router.handle_inbound(adapter, _voice_message(data=b""))
    finally:
        await router.close()

    assert transcriber.calls == []
    assert adapter.transcribed_audio == [
        InboundAudio(b"", "audio/wav", "voice.wav", "platform words")
    ]
    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == f"{VOICE_TRANSCRIPT_PREFIX} platform words"


async def test_platform_transcript_is_the_fallback_when_asr_is_empty(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    transcriber = FakeTranscriber({b"VOICE": ""})
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path, transcriber=transcriber)
    try:
        await router.handle_inbound(adapter, _voice_message())
    finally:
        await router.close()

    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == f"{VOICE_TRANSCRIPT_PREFIX} platform words"
    assert adapter.transcribed_audio == [
        InboundAudio(b"VOICE", "audio/wav", "voice.wav", "platform words")
    ]


async def test_platform_transcript_is_used_without_a_configured_asr(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path)
    try:
        await router.handle_inbound(adapter, _voice_message())
    finally:
        await router.close()

    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == f"{VOICE_TRANSCRIPT_PREFIX} platform words"
    assert len(adapter.transcribed_audio) == 1


async def test_untranscribable_voice_appends_a_prompt_only_system_notice(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    transcriber = FakeTranscriber({b"VOICE": ""})
    adapter = FakeAdapter()
    router = _voice_router(client, tmp_path, transcriber=transcriber)
    try:
        await router.handle_inbound(
            adapter,
            _voice_message(text="listen", transcript=None),
        )
    finally:
        await router.close()

    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text == f"listen\n\n{VOICE_UNTRANSCRIBED_NOTICE}"
    assert VOICE_TRANSCRIPT_PREFIX not in content.text
    assert adapter.sent == []
    assert len(adapter.transcribed_audio) == 1


async def test_voice_message_title_and_no_inbox_files(tmp_path: Path) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    workspace = tmp_path / "workspace"
    router = _voice_router(client, tmp_path)
    try:
        await router.handle_inbound(adapter, _voice_message())
    finally:
        await router.close()

    assert client.created[0][1] == "Voice message"
    assert not (workspace / ".kimi-bridge-inbox").exists()
    content = client.prompts[0][1]
    assert isinstance(content, PromptContent)
    assert content.text is not None
    assert content.text.startswith(VOICE_TRANSCRIPT_PREFIX)


async def test_adapter_owned_splitting_receives_complete_text_snapshots(
    tmp_path: Path,
) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter(message_limit=None)
    now = [100.0]
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path / "workspace",
        model="kimi-code/k3",
        clock=lambda: now[0],
        first_flush_min_chars=0,
    )
    source = "**" + "x" * 11000 + "**"
    try:
        await router.handle_inbound(adapter, _message("hello"))
        client.emit("session-1", _event("turn.started"))
        client.emit("session-1", _event("assistant.delta", delta=source, offset=0))
        await _wait_for(lambda: bool(adapter.sent))
        assert [text for _, _, text in adapter.sent] == [source]
        now[0] += 100
        client.emit(
            "session-1", _event("assistant.delta", delta=" tail", offset=len(source))
        )
        await _wait_for(lambda: bool(adapter.edits))
        assert adapter.edits[-1][1] == source + " tail"
        assert len(adapter.sent) == 1
        await router._send_chunked(
            adapter, _message("").conversation, source, terminal=True
        )
        assert adapter.sent[-1][2] == source
    finally:
        await router.close()


@pytest.mark.parametrize("busy", [False, True])
async def test_archive_detaches_session_and_next_message_creates_new_session(
    tmp_path: Path, busy: bool,
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.bindings["feishu:cli_bot:ou_shared"] = state.bindings["feishu:cli_bot:ou_user"]
    unrelated = ConversationBinding("session-other", str(tmp_path))
    state.bindings["feishu:cli_bot:ou_other"] = unrelated
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(
        client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("work"))
        await router.handle_inbound(adapter, _message("/sessions"))
        active = router._active
        assert active is not None
        stream = active.task
        router._session_choices["shared-list"] = list(client.sessions)
        router._session_choices["other-list"] = [{"id": "session-other"}]
        task_choices = {
            ("archived-chat", _message("").conversation): ("session-control", ("task-1",)),
            ("other-chat", _message("").conversation): ("session-other", ("task-2",)),
        }
        router._task_choices.update(task_choices)
        router._verified_session_profiles.add("session-other")
        client.sessions[0]["busy"] = busy
        await router.handle_inbound(adapter, _message("/archive"))

        assert client.archived == ["session-control"]
        assert store.load().bindings == {"feishu:cli_bot:ou_other": unrelated}
        assert router._state.bindings == store.load().bindings
        assert router._active is None
        assert stream is not None and stream.done()
        assert router._verified_session_profiles == {"session-other"}
        assert router._session_choices == {"other-list": [{"id": "session-other"}]}
        assert router._task_choices == {
            key: choices for key, choices in task_choices.items()
            if choices[0] == "session-other"
        }
        assert client.aborted == client.stopped == []
        await router.handle_inbound(adapter, _message("next task"))
        assert client.created[-1][0] == str(tmp_path)
        assert client.prompts[-1][0] != "session-control"
    finally:
        await router.close()


@pytest.mark.parametrize("command", ["/archive", "/archive session-control", "/archive ?"])
async def test_archive_requires_binding_and_rejects_arguments(tmp_path: Path, command: str) -> None:
    client = FakeKimiClient()
    adapter = FakeAdapter()
    store = StateStore(tmp_path / "state.json")
    if command != "/archive":
        _bind_control_session(store)
    before = store.load().bindings.copy()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message(command))
    finally:
        await router.close()
    assert client.archived == []
    assert store.load().bindings == before
    assert client.created == []
    assert len(adapter.sent) == 1


@pytest.mark.parametrize("error", [
    KimiServerAPIError(50003, "Persistence failed"),
    KimiServerTransportError("Connection lost"),
    KimiServerOperationError("Archive confirmation missing"),
])
async def test_archive_failure_keeps_binding_stream_and_choices(tmp_path: Path, error: KimiServerError) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session(busy=True)]
    client.archive_error = error
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    before = store.load().bindings.copy()
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("work"))
        await router.handle_inbound(adapter, _message("/sessions"))
        choices = router._session_choices.copy()
        active = router._active
        assert active is not None and active.task is not None
        previous_stream = active.task
        await router.handle_inbound(adapter, _message("/archive"))
        assert client.archived == ["session-control"]
        assert store.load().bindings == before
        assert router._session_choices == choices
        assert active is not None
        assert router._active is not None
        assert router._active.session_id == active.session_id
        assert router._active.task is not None and not router._active.task.done()
        assert previous_stream.done()
        assert client.subscriptions == ["session-control", "session-control"]
        reply = adapter.sent[-1][2]
        assert reply.startswith("Command failed: ")
        if isinstance(error, KimiServerAPIError):
            assert error.message in reply
            assert str(error.code) not in reply
        elif isinstance(error, KimiServerTransportError):
            assert "Could not reach Kimi Code" in reply
            assert "Connection lost" not in reply
        else:
            assert str(error) in reply
    finally:
        await router.close()


async def test_archive_closes_pending_controls_without_sending_abort(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    adapter = FakeAdapter()
    router = ChatRouter(
        client, state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path, model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("work"))
        await _wait_for(lambda: bool(adapter.interactions))
        pending = next(iter(router._pending.values()))
        client.sessions[0]["busy"] = True
        await router.handle_inbound(adapter, _message("/archive"))
        assert router._pending == {}
        assert pending.timeout_task is not None and pending.timeout_task.done()
        assert [outcome.state for _, outcome in adapter.outcomes] == ["cancelled"]
        assert client.archived == ["session-1"]
        assert client.aborted == client.stopped == client.resolved_approvals == []
    finally:
        await router.close()


async def test_archive_reaches_kimi_during_compaction_in_the_same_chat(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await asyncio.wait_for(router.handle_inbound(adapter, _message("/compact")), timeout=1)
        assert client.compact_calls
        client.sessions[0]["busy"] = True
        await asyncio.wait_for(router.handle_inbound(adapter, _message("/archive")), timeout=1)
        await _wait_for(lambda: not router._command_tasks)
        assert client.archived == ["session-control"]
        assert router._compaction_waiters == {}
        assert store.load().bindings == {}
        assert router._active is None
        assert len(adapter.edits) == 1
    finally:
        await router.close()


async def test_archive_keeps_an_unrelated_session_stream(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("other work", user_id="ou_other", conversation_id="oc_other"))
        active = router._active
        assert active is not None
        task = active.task
        await router.handle_inbound(adapter, _message("/archive"))
        assert client.archived == ["session-control"]
        assert router._active is active
        assert task is not None and not task.done()
        assert "feishu:cli_bot:ou_other" in store.load().bindings
    finally:
        await router.close()


async def test_archive_stops_snapshot_reads_before_native_terminal_events(tmp_path: Path) -> None:
    class ArchivingClient(FakeKimiClient):
        async def archive_session(self, session_id: str) -> None:
            self.emit(session_id, _event("turn.ended", reason="cancelled"))
            await asyncio.sleep(0)
            await super().archive_session(session_id)

    client = ArchivingClient()
    adapter = FakeAdapter()
    router = ChatRouter(
        client, state_store=StateStore(tmp_path / "state.json"),
        default_workspace=tmp_path, model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("work"))
        await router.handle_inbound(adapter, _message("/archive"))
        assert client.archived == ["session-1"]
        assert client.snapshot_calls == []
        assert router._active is None
    finally:
        await router.close()


@pytest.mark.parametrize("busy_after_failure", [True, False])
async def test_failed_archive_preserves_compaction_tracking(tmp_path: Path, busy_after_failure: bool) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.archive_error = KimiServerAPIError(50003, "Archive rejected")
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("/compact"))
        waiter = router._compaction_waiters["session-control"]
        client.sessions[0]["busy"] = busy_after_failure
        await router.handle_inbound(adapter, _message("/archive"))
        assert router._active is not None
        if busy_after_failure:
            assert router._compaction_waiters["session-control"] is waiter
            assert not waiter.future.done()
            client.emit("session-control", _event("compaction.started", trigger="manual"))
            client.emit("session-control", _event("compaction.completed", result={
                "compactedCount": 7, "tokensBefore": 100, "tokensAfter": 30,
            }))
        await _wait_for(lambda: not router._command_tasks)
        assert len(adapter.edits) == 1
        outcome = waiter.future.result()
        assert outcome.state == ("completed" if busy_after_failure else "unavailable")
        assert store.load().bindings
    finally:
        await router.close()


async def test_archive_serializes_other_bound_chat_prompts(tmp_path: Path) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    class SlowArchiveClient(FakeKimiClient):
        async def archive_session(self, session_id: str) -> None:
            entered.set()
            await release.wait()
            await super().archive_session(session_id)

    client = SlowArchiveClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.bindings["feishu:cli_bot:ou_other"] = state.bindings["feishu:cli_bot:ou_user"]
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        archive = asyncio.create_task(router.handle_inbound(adapter, _message("/archive")))
        await entered.wait()
        prompt = asyncio.create_task(router.handle_inbound(adapter, _message("next task", user_id="ou_other")))
        await asyncio.sleep(0)
        assert not client.prompts
        release.set()
        await asyncio.gather(archive, prompt)
        assert client.archived == ["session-control"]
        assert client.prompts[-1][0] != "session-control"
        assert store.load().bindings["feishu:cli_bot:ou_other"].session_id == client.prompts[-1][0]
    finally:
        await router.close()


async def test_archive_invalidates_listing_started_by_another_chat(tmp_path: Path) -> None:
    entered = asyncio.Event()
    release = asyncio.Event()

    class SlowListingClient(FakeKimiClient):
        async def list_sessions(self, **kwargs: Any) -> list[dict[str, Any]]:
            sessions = await super().list_sessions(**kwargs)
            entered.set()
            await release.wait()
            return sessions

    client = SlowListingClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        listing = asyncio.create_task(router.handle_inbound(adapter, _message("/sessions", user_id="ou_other")))
        await entered.wait()
        archive = asyncio.create_task(router.handle_inbound(adapter, _message("/archive")))
        await asyncio.sleep(0)
        assert client.archived == []
        release.set()
        await asyncio.gather(listing, archive)
        assert router._session_choices == {}
    finally:
        await router.close()


async def test_archive_keeps_original_error_if_stream_restore_fails(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.archive_error = KimiServerAPIError(50003, "Archive rejected")
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=StateStore(tmp_path / "state.json"), default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("work"))
        client.stream_errors["session-1"] = RuntimeError("Reconnect failed")
        await router.handle_inbound(adapter, _message("/archive"))
        assert "Archive rejected" in adapter.sent[-1][2]
        assert "Reconnect failed" in adapter.sent[-1][2]
        assert router._state.bindings
    finally:
        await router.close()


async def test_archive_finishes_cleanup_when_state_save_fails(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.approvals["session-1"] = [_approval()]
    store = StateStore(tmp_path / "state.json")
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("work"))
        await _wait_for(lambda: bool(adapter.interactions))
        store.path.unlink()
        store.path.mkdir()
        with pytest.raises(OSError):
            await router.handle_inbound(adapter, _message("/archive"))
        assert client.archived == ["session-1"]
        assert router._state.bindings == {}
        assert router._active is None
        assert router._pending == {}
        assert [outcome.state for _, outcome in adapter.outcomes] == ["cancelled"]
    finally:
        await router.close()


async def test_first_prompt_reconciles_an_archived_binding_loaded_from_disk(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [{**_control_session(), "archived": True}]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    state = store.load()
    state.bindings["feishu:cli_bot:ou_other"] = state.bindings["feishu:cli_bot:ou_user"]
    store.save(state)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("new work"))
        assert client.prompts[-1][0] != "session-control"
        assert client.subscriptions == [client.prompts[-1][0]]
        bindings = store.load().bindings
        assert "feishu:cli_bot:ou_other" not in bindings
        assert bindings["feishu:cli_bot:ou_user"].session_id == client.prompts[-1][0]
    finally:
        await router.close()


async def test_uncertain_archive_defers_reconnect_until_stored_state_can_be_read(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.archive_error = SessionArchiveUncertain("Archive outcome unknown")
    store = StateStore(tmp_path / "state.json")
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("work"))
        await router.handle_inbound(adapter, _message("/archive"))
        assert router._active is None
        assert client.subscriptions == ["session-1"]
        assert store.load().bindings
        assert "session-1" not in router._verified_session_profiles
        client.sessions[0]["archived"] = True
        await router.handle_inbound(adapter, _message("next work"))
        assert client.prompts[-1][0] != "session-1"
        assert client.subscriptions == ["session-1", client.prompts[-1][0]]
    finally:
        await router.close()


async def test_router_close_joins_pending_compaction_completion(tmp_path: Path) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    await router.handle_inbound(FakeAdapter(), _message("/compact"))
    tasks = tuple(router._command_tasks)
    assert tasks
    await router.close()
    assert all(task.done() for task in tasks)
    assert router._command_tasks == set()
    assert router._compaction_waiters == {}


async def test_reload_default_refresh_failure_invalidates_profile_and_new_sessions_retry(tmp_path: Path) -> None:
    class ConfigFailureClient(FakeKimiClient):
        config_unavailable = False

        async def get_default_model(self) -> str:
            if self.config_unavailable:
                raise KimiServerTransportError("Config unavailable")
            return await super().get_default_model()

    client = ConfigFailureClient()
    client.sessions = [_control_session(model="kimi-code/selected")]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(client, state_store=store, default_workspace=tmp_path, model="kimi-code/k3")
    try:
        await router.handle_inbound(adapter, _message("work"))
        assert "session-control" in router._verified_session_profiles
        client.config_unavailable = True
        client.default_model = "kimi-code/next"
        client.sessions[0]["agent_config"]["permission_mode"] = "auto"
        await router.handle_inbound(adapter, _message("/reload"))
        assert client.reloads == ["session-control"]
        assert "session-control" not in router._verified_session_profiles
        await router.handle_inbound(adapter, _message("continue"))
        assert client.profile_updates[-1] == (
            "session-control", {"permission_mode": "manual"}
        )
        await router.handle_inbound(adapter, _message("/new"))
        assert client.created == []
        assert store.load().bindings["feishu:cli_bot:ou_user"].session_id == "session-control"
        client.config_unavailable = False
        await router.handle_inbound(adapter, _message("/new"))
        assert client.created[-1][2]["model"] == "kimi-code/next"
        created = store.load().bindings["feishu:cli_bot:ou_user"]
        assert (await client.get_session_status(created.session_id)).model == "kimi-code/next"
    finally:
        await router.close()


async def test_api_error_strips_internal_code_and_request_id_from_chat(
    tmp_path: Path, caplog
) -> None:
    client = FakeKimiClient()
    client.sessions = [_control_session()]
    client.undo_error = KimiServerAPIError(
        40911, "Nothing to undo", request_id="req_9f8a7b6c"
    )
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/undo"))
    finally:
        await router.close()

    reply = adapter.sent[-1][2]
    assert reply == "Command failed: Nothing to undo"
    assert "40911" not in reply
    assert "req_9f8a7b6c" not in reply
    assert "req_9f8a7b6c" in caplog.text


async def test_queue_and_lifecycle_replies_omit_raw_internal_ids(
    tmp_path: Path,
) -> None:
    from kimi_bridge.kimi_server import PromptQueue, QueuedPrompt

    class QueueClient(FakeKimiClient):
        async def get_prompt_queue(self, session_id: str) -> PromptQueue:
            return PromptQueue(
                active=QueuedPrompt("prompt_active_uuid", "running", "Current work"),
                waiting=(
                    QueuedPrompt("prompt_wait_uuid", "queued", "Follow up check"),
                ),
            )

        async def cancel_prompt(self, session_id: str, prompt_id: str) -> bool:
            assert prompt_id == "prompt_wait_uuid"
            return True

        async def steer_prompt(self, session_id: str, prompt_id: str) -> None:
            assert prompt_id == "prompt_wait_uuid"

    client = QueueClient()
    client.sessions = [_control_session()]
    store = StateStore(tmp_path / "state.json")
    _bind_control_session(store)
    adapter = FakeAdapter()
    router = ChatRouter(
        client,  # type: ignore[arg-type]
        state_store=store,
        default_workspace=tmp_path,
        model="kimi-code/k3",
    )
    try:
        await router.handle_inbound(adapter, _message("/queue"))
        await router.handle_inbound(adapter, _message("/queue cancel 1"))
        await router.handle_inbound(adapter, _message("/queue steer 1"))
        await router.handle_inbound(adapter, _message("/queue Next task"))
        await router.handle_inbound(adapter, _message("/reload"))
        await router.handle_inbound(adapter, _message("/archive"))
    finally:
        await router.close()

    replies = [text for _ref, _conversation, text in adapter.sent]
    assert "Current work" in replies[0] and "Follow up check" in replies[0]
    assert "`prompt_active_uuid`" in replies[0] and "prompt_wait_uuid" not in replies[0]
    assert "Follow up check" in replies[1] and "prompt_wait_uuid" not in replies[1]
    assert "Follow up check" in replies[2] and "prompt_wait_uuid" not in replies[2]
    assert replies[3] == "Prompt submitted."
    assert "Reloaded the current session" in replies[4] and "session-control" not in replies[4]
    assert "Archived the current session" in replies[5] and "session-control" not in replies[5]


def test_format_sessions_disambiguates_only_colliding_entries() -> None:
    from kimi_bridge.router.formatting import _format_sessions

    distinct_timestamps = _format_sessions(
        [
            {
                "id": "session-1",
                "title": "Kimi: proj",
                "busy": False,
                "metadata": {"cwd": "/tmp/proj"},
                "updated_at": "2026-07-01T10:00:00Z",
            },
            {
                "id": "session-2",
                "title": "Kimi: proj",
                "busy": False,
                "metadata": {"cwd": "/tmp/proj"},
                "updated_at": "2026-07-02T10:00:00Z",
            },
        ]
    )
    assert "Updated: 2026-07-01 10:00:00 UTC" in distinct_timestamps
    assert "Updated: 2026-07-02 10:00:00 UTC" in distinct_timestamps
    assert "session-1" not in distinct_timestamps and "session-2" not in distinct_timestamps

    no_timestamps = _format_sessions(
        [
            {
                "id": "session-1",
                "title": "Kimi: proj",
                "busy": False,
                "metadata": {"cwd": "/tmp/proj"},
            },
            {
                "id": "session-2",
                "title": "Kimi: proj",
                "busy": False,
                "metadata": {"cwd": "/tmp/proj"},
            },
        ]
    )
    assert "`session-1`" in no_timestamps and "`session-2`" in no_timestamps
