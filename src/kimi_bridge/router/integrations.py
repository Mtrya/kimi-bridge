"""On-demand integration inspection and account quota presentation."""

from __future__ import annotations

import logging
import math
from datetime import timezone

from ..kimi_server import AccountQuota, KimiServerOperationError
from ..platforms.base import ConversationRef, PlatformAdapter
from .formatting import _inline_code, _usage_bar


LOGGER = logging.getLogger(__name__)
MCP_RUNTIME_SCOPE = (
    "Connections reflect the most recently created live session."
)
_AUTH_STATUS_LABELS: dict[str, str] = {
    "oauth-required": "OAuth sign-in required",
    "oauth-expired": "OAuth sign-in expired",
    "unavailable": "unavailable",
    "connected": "connected",
    "error": "error",
}


def _format_auth_status(status: str | None) -> str:
    if not status:
        return "unknown"
    return _AUTH_STATUS_LABELS.get(status, status.replace("_", " ").replace("-", " "))


class _IntegrationMixin:
    async def _handle_plugins(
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
            plugins = await self._client.list_plugins()
            name_counts: dict[str, int] = {}
            for item in plugins:
                key = item.name.casefold()
                name_counts[key] = name_counts.get(key, 0) + 1
            blocks = []
            for item in plugins:
                block = (
                    f"**{item.name}** · {'enabled' if item.enabled else 'disabled'} · {item.state}\n"
                    f"{item.skill_count} skill{'s' if item.skill_count != 1 else ''} · "
                    f"{item.server_count} MCP server{'s' if item.server_count != 1 else ''}"
                )
                if name_counts[item.name.casefold()] > 1:
                    block += f"\nID: {_inline_code(item.id)}"
                blocks.append(block)
            text = "\n\n".join(blocks) or "No installed Kimi plugins."
            await self._send_chunked(adapter, conversation, text)
            return
        verb, _, name = argument.partition(" ")
        if verb != "show" or not name.strip():
            await self._send_chunked(
                adapter, conversation, "Usage: /plugins [show <name>]"
            )
            return
        details = await self._client.get_plugin_details(
            binding.session_id, name.strip()
        )
        item = details.plugin
        lines = [
            f"**{item.name}** · {'enabled' if item.enabled else 'disabled'} · {item.state}",
            f"Version: {item.version or 'unavailable'} · ID: {_inline_code(item.id)}",
            "",
            "**Skills**",
            "\n".join(f"- {skill}" for skill in details.skills) or "None",
            "",
            "**MCP servers**",
        ]
        for server in details.servers:
            entry = f"- **{server.name}** · {server.transport} · {'enabled' if server.enabled else 'disabled'}"
            if server.runtime_name and server.runtime_name != server.name:
                entry += f"\n  Runtime: {_inline_code(server.runtime_name)}"
            lines.append(entry)
        if not details.servers:
            lines.append("None")
        diagnostics = ", ".join(f"{count} {severity}" for severity, count in details.diagnostics)
        lines.extend(("", "**Diagnostics**", diagnostics or "None"))
        lines.extend(("", "**Available tools · current session**", "\n".join(f"- {tool}" for tool in details.tools) or "None"))
        await self._send_chunked(adapter, conversation, "\n".join(lines))

    async def _handle_mcp_inspection(
        self,
        conversation_key: str,
        adapter: PlatformAdapter,
        conversation: ConversationRef,
        argument: str,
    ) -> None:
        binding = await self._require_binding(conversation_key, adapter, conversation)
        if binding is None:
            return
        verb, _, name = argument.partition(" ")
        name = name.strip()
        if (
            verb not in {"servers", "show", "restart"}
            or (verb == "servers" and name)
            or (verb in {"show", "restart"} and not name)
        ):
            await self._send_chunked(
                adapter,
                conversation,
                "Usage: /mcp [servers|show <server>|restart <server>]",
            )
            return
        if verb == "restart":
            server = await self._client.restart_mcp_server(name)
            await self._send_chunked(
                adapter,
                conversation,
                f"✓ **Restart acknowledged** · {server.name}\n{MCP_RUNTIME_SCOPE}\nCheck with /mcp show {server.id}.",
            )
            return
        inspection = await self._client.inspect_mcp(
            binding.session_id, selector=name if verb == "show" else None
        )
        lines = [
            "**Connections**",
            MCP_RUNTIME_SCOPE,
        ]
        if verb == "show" and not (
            inspection.servers or inspection.auth_statuses or inspection.tools
        ):
            await self._send_chunked(
                adapter,
                conversation,
                "MCP server was not found in the current runtime or configuration.",
            )
            return
        for server in inspection.servers:
            block = f"\n**{server.name}** · {server.status}\n{server.transport} · {server.tool_count} runtime tools"
            if server.id and server.id != server.name:
                block += f"\nID: {_inline_code(server.id)}"
            lines.append(block)
        if verb == "servers" and not inspection.servers:
            lines.append("No active MCP servers.")
        lines.extend(("", "**Authentication · current session**"))
        auth_lines = [
            f"- {server} · {_format_auth_status(status)}"
            for server, status in inspection.auth_statuses
        ]
        lines.extend(auth_lines or ["No authentication state reported."])
        if verb == "show":
            lines.extend(("", "**Available tools · current session**",
                (
                    "\n".join(
                        f"- {tool.name}"
                        for tool in inspection.tools
                    )
                    or "none"
                ),
            ))
        await self._send_chunked(adapter, conversation, "\n".join(lines))

    async def _account_quota_text(self) -> str:
        try:
            quota = await self._client.get_account_quota()
        except (KimiServerOperationError, TimeoutError):
            LOGGER.warning("account quota could not be read", exc_info=True)
            return "Managed account quota\nUnavailable: account lookup failed."
        return _format_account_quota(quota)


def _format_account_quota(quota: AccountQuota) -> str:
    if not quota.available:
        return "Managed account quota\nUnavailable for this provider/account."
    lines = ["Managed account quota"]
    if not quota.windows:
        lines.append("No quota windows reported.")
    for window in quota.windows:
        ratio = (
            max(0, min(1, window.used_ratio)) if math.isfinite(window.used_ratio) else 0
        )
        text = f"{window.name}: {_usage_bar(ratio)} {ratio * 100:.1f}% used"
        if window.reset_at is not None:
            reset = window.reset_at
            label = (
                reset.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
                if reset.tzinfo is not None
                else reset.isoformat(sep=" ") + " (time zone unspecified)"
            )
            text += f" · resets {label}"
        lines.append(text)
    return "\n".join(lines)
