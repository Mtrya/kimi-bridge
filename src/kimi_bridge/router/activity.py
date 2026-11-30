"""Live native activity inspection and selected background controls."""

from __future__ import annotations

from ..kimi_server import TodoItem
from ..platforms.base import ConversationRef, PlatformAdapter
from .formatting import (
    _agent_label,
    _format_background_outcome,
    _inline_code,
    _one_line,
    _truncate,
)


class _ActivityMixin:
    async def _handle_agents(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        activity = await self._client.inspect_activity(binding.session_id)
        choice_key = (conversation_key, conversation)
        labels = {agent.id: _agent_label(agent) for agent in activity.agents}
        if not argument:
            self._agent_choices.pop(choice_key, None)
            blocks = [f"**Agents · {len(activity.agents)}**"]
            for number, agent in enumerate(activity.agents, 1):
                label = labels[agent.id]
                lines = [f"{number}. **{label}** · {agent.status}"]
                if agent.model:
                    lines.append(f"Model: {agent.model}")
                if agent.parent_id:
                    parent = labels.get(agent.parent_id, "Subagent")
                    lines.append(f"Parent: {parent}")
                if agent.assignment and _one_line(agent.assignment) != label:
                    lines.append(_truncate(_one_line(agent.assignment), 180))
                blocks.append("\n".join(lines))
            await self._send_chunked(adapter, conversation, "\n\n".join(blocks))
            self._agent_choices[choice_key] = (
                binding.session_id,
                tuple((agent.id, labels[agent.id]) for agent in activity.agents),
            )
            return
        verb, _, identifier = argument.partition(" ")
        explicit = identifier.startswith("id ")
        if explicit:
            identifier = identifier[3:].strip()
        if verb not in {"show", "background"} or not identifier or " " in identifier:
            await self._send_chunked(
                adapter, conversation, "Usage: /agents [show|background <n|id>]"
            )
            return
        agent_label: str | None = None
        if identifier.isdecimal() and not explicit:
            choices = self._agent_choices.get(choice_key)
            if (
                choices is None
                or choices[0] != binding.session_id
                or len(identifier) > len(str(len(choices[1])))
                or not 1 <= int(identifier) <= len(choices[1])
            ):
                await self._send_chunked(
                    adapter,
                    conversation,
                    "Agent number unavailable. Run /agents again.",
                )
                return
            identifier, agent_label = choices[1][int(identifier) - 1]
        if verb == "background":
            outcome = await self._client.background_agent(
                binding.session_id, identifier
            )
            outcome_text = _format_background_outcome(outcome)
            resolved_label = agent_label or labels.get(identifier)
            reply = (
                f"Agent {outcome_text}: {resolved_label}"
                if resolved_label
                else f"Agent {outcome_text}."
            )
            await self._send_chunked(adapter, conversation, reply)
            return
        agent = next(
            (agent for agent in activity.agents if agent.id == identifier), None
        )
        if agent is None:
            await self._send_chunked(
                adapter, conversation, "Agent is no longer discoverable."
            )
            return
        lines = [
            f"**{labels[agent.id]}** · {agent.status}",
            f"Model: {agent.model or 'unavailable'}",
        ]
        if agent.parent_id:
            parent = labels.get(agent.parent_id, agent.parent_id)
            lines.append(f"Parent: {parent}")
        if agent.assignment:
            lines.extend(("", "**Assignment**", agent.assignment))
        if agent.task:
            lines.append(
                f"Task: {'background' if agent.task.detached else 'foreground'} ({_inline_code(agent.task.id)})"
            )
        lines.append(f"Agent ID: {_inline_code(agent.id)}")
        lines.extend(("", *_todo_lines(agent.todos)))
        await self._send_chunked(adapter, conversation, "\n".join(lines))

    async def _handle_todos(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        if argument not in {"", "all"}:
            await self._send_chunked(adapter, conversation, "Usage: /todos [all]")
            return
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        activity = await self._client.inspect_activity(binding.session_id)
        if argument == "all":
            blocks = [
                f"**{_agent_label(agent)}**\n" + "\n".join(_todo_lines(agent.todos))
                for agent in activity.agents
            ]
        else:
            blocks = [
                "\n".join(_todo_lines(agent.todos))
                for agent in activity.agents
                if agent.id == "main"
            ]
        await self._send_chunked(
            adapter, conversation, "\n\n".join(blocks) or "No live agent todos."
        )


def _todo_lines(items: tuple[TodoItem, ...]) -> list[str]:
    counts = {
        status: sum(item.status == status for item in items)
        for status in ("done", "in_progress", "pending")
    }
    markers = {"done": "✓", "in_progress": "→", "pending": "○"}
    return [
        f"**Todos · {counts['done']}/{len(items)} completed**",
        f"{counts['in_progress']} in progress · {counts['pending']} pending",
        *(f"{markers[item.status]} {item.title}" for item in items),
    ]
