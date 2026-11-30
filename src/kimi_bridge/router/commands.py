"""Bridge command parsing and command-specific orchestration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import replace
from functools import partial
from typing import cast

from ..kimi_server import (
    GoalControl,
    KimiServerOperationError,
    KimiServerProtocolError,
    PromptDelivery,
    TaskStatus,
)
from ..platforms.base import ActorRef, ConversationRef, MessageRef, PlatformAdapter
from ..state import PERMISSION_MODES
from .help import command_help_details, render_help_index
from .formatting import (
    HISTORY_DEFAULT_COUNT,
    HISTORY_MAX_COUNT,
    HISTORY_MESSAGE_LIMIT,
    HISTORY_RECAP_COUNT,
    _effective_model,
    _find_model,
    _format_background_outcome,
    _format_goal,
    _format_history,
    _format_mcp_tools,
    _format_models,
    _format_operation_error_detail,
    _format_secondary_models,
    _format_sessions,
    _format_skills,
    _format_status,
    _format_task_detail,
    _format_tasks,
    _format_usage,
    _model_effort_choices,
    _model_supports_thinking,
    _session_label,
    _sort_tasks,
    _task_summary,
)
from .models import _CompactionWaiter
from .integrations import _IntegrationMixin
from .workspace import _WorkspaceMixin, _parse_new_options
from .activity import _ActivityMixin
from .session_controls import _SessionControlsMixin


LOGGER = logging.getLogger(__name__)


TASK_OUTPUT_BYTES = 8 * 1024
TASK_STATUSES: frozenset[str] = frozenset(
    {"completed", "failed", "cancelled"}
)
PERMISSION_MODE_DESCRIPTIONS = {
    "manual": "Approvals and questions can be answered in chat.",
    "auto": "Regular tools are auto-approved; questions are skipped. Feishu/Telegram still review plans.",
    "yolo": "Regular tools are auto-approved; questions and plan review remain interactive.",
}
_BOUND_INSPECTION_COMMANDS = frozenset(
    {"/status", "/tasks", "/history", "/title", "/usage", "/queue", "/swarm", "/agents", "/todos"}
)

class _CommandMixin(_SessionControlsMixin, _ActivityMixin, _WorkspaceMixin, _IntegrationMixin):
    async def _handle_command(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        actor: ActorRef,
        text: str,
    ) -> Callable[[], Awaitable[None]] | None:
        command, _, argument = text.partition(" ")
        command = command.lower()
        argument = argument.strip()

        details = command_help_details(command, argument)
        if details is not None:
            await self._send_chunked(adapter, conversation, details)
            return
        if command == "/help":
            await self._send_chunked(adapter, conversation, render_help_index())
            return
        if command in _BOUND_INSPECTION_COMMANDS:
            await self._restore_bound_stream(
                conversation_key, adapter, conversation, actor
            )
        if command == "/new":
            try:
                workspace_argument, environment_id, environment_cwd = _parse_new_options(argument)
                workspace = await self._resolve_new_workspace(workspace_argument)
            except ValueError as exc:
                await self._send_chunked(adapter, conversation, str(exc))
                return
            title = f"Kimi: {workspace.name or workspace}"
            binding = await self._create_and_bind(
                conversation_key,
                workspace,
                title,
                adapter,
                conversation,
                actor,
                environment_id=environment_id,
                environment_cwd=environment_cwd,
            )
            target = await self._client.get_file_context(binding.session_id) if environment_id else None
            await self._send_chunked(
                adapter,
                conversation,
                f"Created session **{title}**\nWorkspace: {binding.workspace}" + (f"\nEnvironment: {target.environment_id}\nTarget working directory: {target.cwd}" if target is not None else ""),
            )
            return
        if command == "/archive":
            if argument:
                await self._send_chunked(adapter, conversation, "Usage: /archive")
                return
            binding = await self._require_binding(
                conversation_key, adapter, conversation
            )
            if binding is None:
                return
            await self._archive_session(binding.session_id)
            await self._send_chunked(
                adapter,
                conversation,
                "Archived the current session. "
                "Your next message will start a new session.",
            )
            return
        if command == "/sessions":
            verb, _, keyword = argument.partition(" ")
            if verb == "search":
                keyword = keyword.strip()
                if not keyword:
                    await self._send_chunked(
                        adapter, conversation, "Usage: /sessions search <keyword>"
                    )
                    return
                sessions = await self._search_sessions(keyword)
            elif argument == "archived":
                sessions = await self._list_recent_sessions(archived_only=True)
            elif not argument:
                sessions = await self._list_recent_sessions()
            else:
                await self._send_chunked(adapter, conversation, "Usage: /sessions [archived] | /sessions search <keyword>")
                return
            self._session_choices[conversation_key] = sessions
            await self._send_chunked(adapter, conversation, _format_sessions(sessions))
            return
        if command == "/switch":
            if not argument:
                await self._send_chunked(
                    adapter, conversation, "Usage: /switch <n|id|title>"
                )
                return
            session = await self._resolve_session(conversation_key, argument)
            if session is None and not argument.isdecimal():
                matches = await self._match_sessions_by_title(argument)
                if len(matches) == 1:
                    session = matches[0]
                elif len(matches) > 1:
                    candidates = matches[: self._session_list_limit]
                    self._session_choices[conversation_key] = candidates
                    await self._send_chunked(
                        adapter,
                        conversation,
                        "Multiple sessions match; refine with /switch <n>:\n\n"
                        + _format_sessions(candidates),
                    )
                    return
            if session is None:
                await self._send_chunked(
                    adapter, conversation, f"Session not found: {argument}"
                )
                return
            if session.get("archived"):
                await self._send_chunked(adapter, conversation, "Use /restore to restore an archived session.")
                return
            try:
                binding = await self._bind_selected_session(
                    conversation_key, session, adapter, conversation, actor
                )
            except KimiServerOperationError as exc:
                await self._send_chunked(
                    adapter,
                    conversation,
                    f"Could not switch to {_session_label(session)}: {_format_operation_error_detail(exc)}",
                )
                return
            recap = await self._history_recap(binding.session_id)
            confirmation = f"Switched to **{_session_label(session)}**"
            if recap is not None:
                confirmation += f"\n\n{recap}"
            await self._send_chunked(adapter, conversation, confirmation)
            return
        if command == "/fork":
            await self._handle_fork(conversation_key, adapter, conversation, actor, argument)
            return
        if command == "/restore":
            await self._handle_restore(conversation_key, adapter, conversation, actor, argument)
            return
        if command == "/btw":
            await self._handle_btw(conversation_key, adapter, conversation, actor, argument)
            return
        if command == "/queue":
            await self._handle_queue(conversation_key, adapter, conversation, actor, argument)
            return
        if command == "/swarm":
            await self._handle_swarm(conversation_key, adapter, conversation, argument)
            return
        if command == "/model":
            await self._handle_model(conversation_key, adapter, conversation, argument)
            return
        if command == "/secondary-model":
            await self._handle_secondary_model(adapter, conversation, argument)
            return
        if command == "/effort":
            await self._handle_effort(conversation_key, adapter, conversation, argument)
            return
        if command == "/plan":
            await self._handle_plan(conversation_key, adapter, conversation, argument)
            return
        if command == "/status":
            if argument:
                await self._send_chunked(adapter, conversation, "Usage: /status")
                return
            await self._handle_status(conversation_key, adapter, conversation)
            return
        if command == "/title":
            await self._handle_title(conversation_key, adapter, conversation, argument)
            return
        if command == "/usage":
            if argument:
                await self._send_chunked(adapter, conversation, "Usage: /usage")
                return
            await self._handle_usage(conversation_key, adapter, conversation)
            return
        if command == "/agents":
            await self._handle_agents(conversation_key, adapter, conversation, argument)
            return
        if command == "/todos":
            await self._handle_todos(conversation_key, adapter, conversation, argument)
            return
        if command == "/tasks":
            await self._handle_tasks(conversation_key, adapter, conversation, argument)
            return
        if command == "/skills":
            await self._handle_skills(
                conversation_key,
                adapter,
                conversation,
                actor,
                argument,
            )
            return
        if command == "/plugins":
            await self._handle_plugins(conversation_key, adapter, conversation, argument)
            return
        if command == "/mcp":
            if argument:
                await self._handle_mcp_inspection(conversation_key, adapter, conversation, argument)
            else:
                await self._handle_mcp(conversation_key, adapter, conversation)
            return
        if command == "/compact":
            return await self._handle_compact(
                conversation_key,
                adapter,
                conversation,
                actor,
                argument,
            )
        if command == "/history":
            await self._handle_history(
                conversation_key, adapter, conversation, argument
            )
            return
        if command == "/undo":
            await self._handle_undo(conversation_key, adapter, conversation, argument)
            return
        if command == "/goal":
            await self._handle_goal(
                conversation_key,
                adapter,
                conversation,
                actor,
                argument,
            )
            return
        if command == "/environments":
            if argument:
                await self._send_chunked(adapter, conversation, "Usage: /environments")
                return
            binding = await self._require_binding(conversation_key, adapter, conversation)
            if binding is not None:
                environments = await self._client.list_environments(binding.session_id)
                blocks = [f"**{item.id}** · {item.kind}\n{item.status}" for item in environments]
                await self._send_chunked(adapter, conversation, "**Execution targets**\n\n" + "\n\n".join(blocks))
            return
        if command == "/workspace":
            await self._handle_workspace(conversation_key, adapter, conversation, argument)
            return
        if command == "/files":
            await self._handle_files(conversation_key, adapter, conversation, argument)
            return
        if command == "/render-thinking":
            await self._handle_render_thinking(
                conversation_key,
                adapter,
                conversation,
                actor,
                argument,
            )
            return
        if command == "/mode":
            if not adapter.supports_interactions:
                await self._send_chunked(
                    adapter,
                    conversation,
                    "This platform can't present approval or question prompts, "
                    "so permission mode stays fixed at auto.",
                )
                return
            if argument not in PERMISSION_MODES:
                await self._send_chunked(
                    adapter,
                    conversation,
                    "Usage: /mode <manual|auto|yolo>",
                )
                return
            binding = await self._require_binding(
                conversation_key, adapter, conversation
            )
            if binding is None:
                return
            await self._client.update_profile(
                binding.session_id, permission_mode=argument
            )
            self._set_binding(
                conversation_key, replace(binding, permission_mode=argument)
            )
            await self._send_chunked(
                adapter,
                conversation,
                f"Permission mode: {argument}\n{PERMISSION_MODE_DESCRIPTIONS[argument]}",
            )
            return
        if command == "/stop":
            binding = await self._require_binding(
                conversation_key, adapter, conversation
            )
            if binding is None:
                return
            await self._cancel_active_work(
                conversation_key,
                binding.session_id,
                detail="Cancelled by /stop.",
                session_wide=True,
            )
            await self._send_chunked(adapter, conversation, "Stopped.")
            return
        if command == "/reload":
            if argument:
                await self._send_chunked(
                    adapter, conversation, "Usage: /reload"
                )
                return
            binding = await self._require_binding(
                conversation_key, adapter, conversation
            )
            if binding is None:
                return
            status = await self._require_idle(
                binding, adapter, conversation, "Reload"
            )
            if status is None:
                return
            await self._client.reload_session(binding.session_id)
            self._verified_session_profiles.discard(binding.session_id)
            self._model = await self._client.get_default_model()
            await self._verify_session_profile(
                binding.session_id,
                binding.permission_mode,
                replace_existing=False,
            )
            await self._send_chunked(
                adapter,
                conversation,
                "Reloaded the current session with the latest Kimi Code configuration.",
            )
            return

        await self._send_chunked(
            adapter, conversation, f"Unknown command: {command}\nUse /help."
        )

    async def _handle_model(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            profile, status, models = await asyncio.gather(
                self._client.get_session_profile(binding.session_id),
                self._client.get_session_status(binding.session_id),
                self._client.list_models(),
            )
            await self._send_chunked(
                adapter,
                conversation,
                _format_models(_effective_model(profile, status, self._model), models),
            )
            return

        status = await self._client.get_session_status(binding.session_id)
        models = await self._client.list_models()
        selected = next((model for model in models if model.alias == argument), None)
        if selected is None:
            await self._send_chunked(
                adapter,
                conversation,
                f"Unknown model alias: {argument}\nUse /model to list exact aliases.",
            )
            return

        current_effort = status.thinking_effort
        choices = _model_effort_choices(selected)
        if current_effort in choices:
            next_effort = current_effort
        elif selected.default_effort in selected.support_efforts:
            assert selected.default_effort is not None
            next_effort = selected.default_effort
        elif not selected.support_efforts:
            next_effort = "on" if _model_supports_thinking(selected) else "off"
        else:
            raise KimiServerProtocolError(
                f"model {selected.alias} advertises efforts without a valid default"
            )
        await self._client.update_profile(
            binding.session_id,
            model=selected.alias,
            thinking=next_effort,
        )
        lines = [f"Model: {selected.alias}"]
        if next_effort != current_effort:
            lines.append(f"Thinking effort adjusted: {current_effort} -> {next_effort}")
        if status.busy:
            lines.append("Later requests use this selection; an already sent request keeps its settings.")
        await self._send_chunked(adapter, conversation, "\n".join(lines))

    async def _handle_effort(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            profile, status, models = await asyncio.gather(
                self._client.get_session_profile(binding.session_id),
                self._client.get_session_status(binding.session_id),
                self._client.list_models(),
            )
            model = _find_model(models, _effective_model(profile, status, self._model))
            choices = ", ".join(_model_effort_choices(model))
            await self._send_chunked(
                adapter,
                conversation,
                f"Thinking effort: {status.thinking_effort}\nValid choices: {choices}",
            )
            return

        status = await self._client.get_session_status(binding.session_id)
        profile, models = await asyncio.gather(
            self._client.get_session_profile(binding.session_id),
            self._client.list_models(),
        )
        model = _find_model(models, _effective_model(profile, status, self._model))
        choices = _model_effort_choices(model)
        if argument not in choices:
            await self._send_chunked(
                adapter,
                conversation,
                f"Unsupported effort for {model.alias}: {argument}\nValid choices: {', '.join(choices)}",
            )
            return
        if argument == status.thinking_effort:
            await self._send_chunked(
                adapter,
                conversation,
                f"Thinking effort already: {argument}",
            )
            return
        await self._client.update_profile(binding.session_id, thinking=argument)
        text = f"Thinking effort: {argument}"
        if status.busy:
            text += "\nLater requests use this selection; an already sent request keeps its settings."
        await self._send_chunked(adapter, conversation, text)

    async def _handle_secondary_model(
        self,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        if not argument:
            config, models = await asyncio.gather(
                self._client.get_secondary_model(),
                self._client.list_models(),
            )
            await self._send_chunked(
                adapter,
                conversation,
                _format_secondary_models(config, models),
            )
            return

        parts = argument.split(maxsplit=2)
        editing_entry = parts[0] == "set"
        if editing_entry and len(parts) != 3:
            await self._send_chunked(
                adapter, conversation, "Usage: /secondary-model set <alias> <description>"
            )
            return
        alias = parts[1] if editing_entry else argument
        models = await self._client.list_models()
        if not any(model.alias == alias for model in models):
            await self._send_chunked(
                adapter,
                conversation,
                f"Unknown model alias: {alias}\n"
                "Use /secondary-model to list exact aliases.",
            )
            return
        if editing_entry:
            updated = await self._client.set_secondary_model_entry(alias, parts[2])
            await self._send_chunked(
                adapter,
                conversation,
                f"Secondary model pool entry: {alias}\n{parts[2]}\n"
                f"Default secondary model: {updated.default_model}",
            )
            return
        await self._client.set_secondary_model(alias)
        await self._send_chunked(
            adapter,
            conversation,
            f"Secondary model: {argument}\n"
            "Saved in Kimi Code's global subagent model configuration.",
        )

    async def _handle_plan(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        if argument not in {"", "on", "off"}:
            await self._send_chunked(adapter, conversation, "Usage: /plan [on|off]")
            return
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            status = await self._client.get_session_status(binding.session_id)
            await self._send_chunked(
                adapter,
                conversation,
                f"Current plan mode: {'on' if status.plan_mode else 'off'}",
            )
            return
        status = await self._require_idle(
            binding, adapter, conversation, "Plan-mode changes"
        )
        if status is None:
            return
        enabled = argument == "on"
        if status.plan_mode == enabled:
            await self._send_chunked(
                adapter, conversation, f"Plan mode already: {argument}"
            )
            return
        await self._client.update_profile(binding.session_id, plan_mode=enabled)
        await self._send_chunked(adapter, conversation, f"Plan mode: {argument}")

    async def _handle_status(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        profile, status, server_version, context = await asyncio.gather(
            self._client.get_session_profile(binding.session_id),
            self._client.get_session_status(binding.session_id),
            self._client.get_server_version(),
            self._client.get_file_context(binding.session_id),
        )
        await self._send_chunked(
            adapter,
            conversation,
            _format_status(
                profile,
                status,
                binding.permission_mode,
                server_version,
                self._model,
                context,
            ),
        )

    async def _handle_title(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            profile = await self._client.get_session_profile(binding.session_id)
            await self._send_chunked(adapter, conversation, f"Title: {profile.title}")
            return
        await self._client.update_profile(binding.session_id, title=argument)
        await self._send_chunked(adapter, conversation, f"Title: {argument}")

    async def _handle_usage(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        usage = await self._client.get_session_usage(binding.session_id)
        account = await self._account_quota_text()
        await self._send_chunked(adapter, conversation, _format_usage(usage) + "\n\n" + account)

    async def _handle_render_thinking(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        actor: ActorRef,
        argument: str,
    ) -> None:
        if argument not in {"", "on", "off"}:
            await self._send_chunked(
                adapter, conversation, "Usage: /render-thinking [on|off]"
            )
            return
        if argument == "on" and not adapter.supports_interactions:
            await self._send_chunked(
                adapter,
                conversation,
                "This platform doesn't offer a separate thinking stream, so thinking "
                "rendering stays off.",
            )
            return
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            state = "on" if binding.render_thinking else "off"
            await self._send_chunked(
                adapter, conversation, f"Thinking rendering: {state}"
            )
            return

        enabled = argument == "on"
        changed = binding.render_thinking != enabled
        if changed:
            binding = replace(binding, render_thinking=enabled)
            self._set_binding(conversation_key, binding)

        if enabled:
            await self._ensure_active_stream(
                conversation_key,
                binding.session_id,
                adapter,
                conversation,
                actor,
            )
            await self._backfill_thinking(self._active)
        else:
            active = self._active
            if active is not None and active.conversation_key == conversation_key:
                await self._cancel_delayed_flush(active.thinking)

        qualifier = "" if changed else " already"
        await self._send_chunked(
            adapter,
            conversation,
            f"Thinking rendering{qualifier}: {argument}",
        )

    async def _handle_tasks(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument or argument == "all" or argument in TASK_STATUSES:
            status = (
                None
                if argument == "all"
                else cast(TaskStatus, argument or "running")
            )
            tasks = _sort_tasks(
                await self._client.list_tasks(binding.session_id, status=status)
            )
            choice_key = (conversation_key, conversation)
            self._task_choices.pop(choice_key, None)
            await self._send_chunked(
                adapter, conversation, _format_tasks(tasks, status)
            )
            self._task_choices[choice_key] = (
                binding.session_id,
                tuple((task.id, _task_summary(task)) for task in tasks),
            )
            return
        parts = argument.split()
        explicit_id = len(parts) == 3 and parts[1] == "id"
        if (len(parts) == 2 or explicit_id) and parts[0] in {"show", "cancel", "background"}:
            task_id = parts[-1]
            task_label: str | None = None
            if not explicit_id and task_id.isdecimal():
                choices = self._task_choices.get((conversation_key, conversation))
                if (
                    choices is None
                    or choices[0] != binding.session_id
                    or len(task_id) > len(str(len(choices[1])))
                    or not 1 <= int(task_id) <= len(choices[1])
                ):
                    await self._send_chunked(
                        adapter,
                        conversation,
                        "Task number unavailable. Run /tasks to list tasks in this session.",
                    )
                    return
                task_id, task_label = choices[1][int(task_id) - 1]
            if parts[0] == "show":
                task = await self._client.get_task(
                    binding.session_id,
                    task_id,
                    output_bytes=TASK_OUTPUT_BYTES,
                )
                await self._send_chunked(adapter, conversation, _format_task_detail(task))
            elif parts[0] == "background":
                outcome = await self._client.background_task(binding.session_id, task_id)
                outcome_text = _format_background_outcome(outcome)
                reply = (
                    f"Task {outcome_text}: {task_label}"
                    if task_label
                    else f"Task {outcome_text}."
                )
                await self._send_chunked(adapter, conversation, reply)
            else:
                await self._client.cancel_task(binding.session_id, task_id)
                reply = (
                    f"Cancelled task: {task_label}"
                    if task_label
                    else "Cancelled task."
                )
                await self._send_chunked(adapter, conversation, reply)
            return
        await self._send_chunked(
            adapter,
            conversation,
            "Usage: /tasks [all|completed|failed|cancelled] | /tasks show <n|id> | /tasks cancel <n|id> | /tasks background <n|id>\n"
            "Use /tasks show id <id> or /tasks cancel id <id> for an exact ID, including numeric IDs.",
        )

    async def _handle_skills(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        actor: ActorRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        if not argument:
            skills = await self._client.list_skills(binding.session_id)
            await self._send_chunked(adapter, conversation, _format_skills(skills))
            return

        verb, _, activation = argument.partition(" ")
        activation = activation.strip()
        if verb != "run" or not activation:
            await self._send_chunked(
                adapter,
                conversation,
                "Usage: /skills run <name> [args]",
            )
            return
        skill_name, _, args = activation.partition(" ")
        status = await self._require_idle(
            binding, adapter, conversation, "Skill activation"
        )
        if status is None:
            return
        skills = await self._client.list_skills(binding.session_id)
        if not any(skill.name == skill_name for skill in skills):
            await self._send_chunked(
                adapter,
                conversation,
                f"Unknown skill: {skill_name}\nUse /skills to list exact names.",
            )
            return
        await self._ensure_active_stream(
            conversation_key,
            binding.session_id,
            adapter,
            conversation,
            actor,
        )
        await self._client.activate_skill(
            binding.session_id, skill_name, args=args.strip()
        )

    async def _handle_mcp(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        tools = await self._client.list_tools(binding.session_id)
        await self._send_chunked(adapter, conversation, _format_mcp_tools(tools))

    async def _handle_compact(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        actor: ActorRef,
        argument: str,
    ) -> Callable[[], Awaitable[None]] | None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        status = await self._require_idle(binding, adapter, conversation, "Compaction")
        if status is None:
            return

        progress = await adapter.send_text(conversation, "Compacting...")
        if binding.session_id in self._compaction_waiters:
            text = "Compaction failed: another compaction is already being tracked."
            if adapter.supports_edits:
                await adapter.edit_text(progress, text)
            else:
                await self._send_chunked(adapter, conversation, text)
            return
        future = asyncio.get_running_loop().create_future()
        waiter = _CompactionWaiter(future=future)
        self._compaction_waiters[binding.session_id] = waiter
        try:
            await self._ensure_active_stream(
                conversation_key,
                binding.session_id,
                adapter,
                conversation,
                actor,
            )
            await self._client.compact_session(
                binding.session_id, instruction=argument or None
            )
        except Exception as exc:
            if not future.done():
                future.set_exception(exc)
        except BaseException:
            self._compaction_waiters.pop(binding.session_id, None)
            if future.done() and not future.cancelled():
                future.exception()
            raise
        completion = partial(
            self._finish_compact, binding.session_id, waiter, adapter, conversation, progress
        )
        if future.done():
            await completion()
            return None
        return completion

    async def _finish_compact(
        self,
        session_id: str,
        waiter: _CompactionWaiter,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        progress: MessageRef,
    ) -> None:
        future = waiter.future
        try:
            outcome = await future
            if outcome.state == "completed":
                assert outcome.compacted_count is not None
                assert outcome.tokens_before is not None
                assert outcome.tokens_after is not None
                text = (
                    f"Compaction complete: {outcome.compacted_count} prompts compacted; "
                    f"tokens {outcome.tokens_before} -> {outcome.tokens_after}."
                )
            elif outcome.state == "blocked":
                text = "Compaction failed: Kimi blocked the compaction."
            elif outcome.state == "unavailable":
                text = "Compaction result unavailable after reconnect. Check /history."
            else:
                text = "Compaction failed: Kimi cancelled the compaction."
        except Exception as exc:
            LOGGER.error("compaction failed", exc_info=exc)
            text = f"Compaction failed: {_format_operation_error_detail(exc)}"
        finally:
            if self._compaction_waiters.get(session_id) is waiter:
                self._compaction_waiters.pop(session_id)
            if future.done() and not future.cancelled():
                future.exception()
        if adapter.supports_edits:
            await adapter.edit_text(progress, text)
        else:
            await self._send_chunked(adapter, conversation, text)

    async def _handle_history(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        arguments = argument.split()
        full = arguments.count("full") == 1
        if full:
            arguments.remove("full")
        if not arguments:
            count = HISTORY_DEFAULT_COUNT
        elif len(arguments) == 1 and (
            arguments[0].isascii()
            and arguments[0].isdecimal()
            and 1 <= int(arguments[0]) <= HISTORY_MAX_COUNT
        ):
            count = int(arguments[0])
        else:
            await self._send_chunked(
                adapter,
                conversation,
                f"Usage: /history [1-{HISTORY_MAX_COUNT}] [full]",
            )
            return
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        snapshot = await self._client.get_snapshot(binding.session_id)
        formatted = _format_history(
            snapshot,
            count,
            max_message_chars=None if full else HISTORY_MESSAGE_LIMIT,
        )
        await self._send_chunked(
            adapter, conversation, formatted or "No history yet."
        )

    async def _history_recap(self, session_id: str) -> str | None:
        """Best-effort newest-messages recap for undo/switch confirmations."""

        try:
            snapshot = await self._client.get_snapshot(session_id)
        except KimiServerOperationError:
            LOGGER.exception("history recap snapshot failed")
            return None
        return _format_history(snapshot, HISTORY_RECAP_COUNT)

    async def _handle_undo(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        parts = argument.split()
        if not parts:
            count = 1
        elif len(parts) == 1 and parts[0].isascii() and parts[0].isdecimal():
            count = int(parts[0])
            if count == 0:
                await self._send_chunked(
                    adapter, conversation, "Usage: /undo [positive-count]"
                )
                return
        else:
            await self._send_chunked(
                adapter, conversation, "Usage: /undo [positive-count]"
            )
            return
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        status = await self._require_idle(binding, adapter, conversation, "Undo")
        if status is None:
            return
        await self._client.undo_session(binding.session_id, count=count)
        recap = await self._history_recap(binding.session_id)
        confirmation = f"Undid {count} history {'step' if count == 1 else 'steps'}."
        if recap is not None:
            confirmation += f"\n\n{recap}"
        await self._send_chunked(adapter, conversation, confirmation)

    async def _handle_goal(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        actor: ActorRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return

        if not argument or argument == "status":
            goal = await self._client.get_goal(binding.session_id)
            await self._send_chunked(adapter, conversation, _format_goal(goal))
            return

        first, separator, remainder = argument.partition(" ")
        if first == "edit":
            if not remainder.strip():
                await self._send_chunked(adapter, conversation, "Usage: /goal edit <objective>")
                return
            status = await self._client.get_session_status(binding.session_id)
            goal = await self._client.edit_goal(binding.session_id, remainder.strip())
            text = _format_goal(goal)
            if status.busy:
                text += "\nThe running turn continues; the objective applies from the next turn."
            await self._send_chunked(adapter, conversation, text)
            return
        if first in {"status", "pause", "resume", "cancel"} and separator:
            await self._send_chunked(
                adapter,
                conversation,
                "Objectives beginning with status, pause, resume, or cancel must use /goal -- <objective>.",
            )
            return

        if argument in {"pause", "cancel"}:
            goal = await self._client.get_goal(binding.session_id)
            if goal is None:
                await self._send_chunked(adapter, conversation, "No active goal.")
                return
            await self._cancel_active_work(
                conversation_key,
                binding.session_id,
                detail=f"Cancelled by /goal {argument}.",
            )
            await self._client.update_profile(
                binding.session_id, goal_control=cast(GoalControl, argument)
            )
            await self._send_chunked(
                adapter,
                conversation,
                "Goal paused." if argument == "pause" else "Goal cancelled.",
            )
            return

        if argument == "resume":
            goal = await self._client.get_goal(binding.session_id)
            if goal is None:
                await self._send_chunked(adapter, conversation, "No active goal.")
                return
            status = await self._require_idle(
                binding, adapter, conversation, "Goal resume"
            )
            if status is None:
                return
            await self._ensure_active_stream(
                conversation_key,
                binding.session_id,
                adapter,
                conversation,
                actor,
            )
            await self._client.update_profile(binding.session_id, goal_control="resume")
            await self._send_chunked(adapter, conversation, "Goal resumed.")
            return

        if first == "--":
            objective = remainder.strip()
            if not objective:
                await self._send_chunked(
                    adapter, conversation, "Usage: /goal -- <objective>"
                )
                return
        else:
            objective = argument

        goal = await self._client.get_goal(binding.session_id)
        if goal is not None:
            await self._send_chunked(
                adapter,
                conversation,
                "A goal already exists. Use /goal edit to revise its objective, or pause, resume, or cancel it.",
            )
            return
        status = await self._require_idle(
            binding, adapter, conversation, "Goal creation"
        )
        if status is None:
            return
        await self._ensure_active_stream(
            conversation_key,
            binding.session_id,
            adapter,
            conversation,
            actor,
        )
        await self._client.update_profile(binding.session_id, goal_objective=objective)
        try:
            result = await self._client.submit_prompt(
                binding.session_id,
                objective,
                delivery=PromptDelivery.ENQUEUE,
                permission_mode=binding.permission_mode,
            )
        except KimiServerOperationError as exc:
            await self._report_operation_error(
                adapter, conversation, exc, operation="Goal created; initial prompt"
            )
            return
        await self._report_prompt_outcome(
            adapter, conversation, result, operation="Goal created; initial prompt"
        )
