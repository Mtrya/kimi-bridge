"""Public types and errors for the Kimi server boundary."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from datetime import datetime
from typing import Any, Literal

from ..interactions import ApprovalRequest, QuestionRequest


class KimiServerError(RuntimeError):
    """Base error for the bridge's kimi-server boundary."""


class KimiServerStartupError(KimiServerError):
    """The managed server could not become ready."""


class KimiServerAuthenticationError(KimiServerStartupError):
    """kimi-code is not authenticated on this host."""


class KimiServerOperationError(KimiServerError):
    """An operation failed without invalidating the client or its protocol."""


class KimiServerAPIError(KimiServerOperationError):
    """A REST call returned a non-zero kimi-server envelope code."""

    def __init__(
        self,
        code: int | float,
        message: str,
        *,
        request_id: str | None = None,
        details: Any = None,
    ) -> None:
        suffix = f" (request_id={request_id})" if request_id else ""
        super().__init__(f"kimi server API error {code}: {message}{suffix}")
        self.code = code
        self.message = message
        self.request_id = request_id
        self.details = details


class FileAccessError(KimiServerOperationError):
    """A native file operation rejected a directory or a disallowed path."""

    def __init__(self, reason: Literal["directory", "path_rejected"]) -> None:
        self.reason = reason
        super().__init__(
            "The selected path is a directory."
            if reason == "directory"
            else "Kimi rejected the file path."
        )


class KimiServerProtocolError(KimiServerError):
    """The server violated or rejected the expected REST/WebSocket protocol."""


class KimiServerTransportError(KimiServerOperationError):
    """A REST request could not complete at the HTTP transport boundary."""


class SessionArchiveUncertain(KimiServerOperationError):
    """The archive acknowledgement and subsequent metadata check both failed."""


class PromptDelivery(Enum):
    ENQUEUE = "enqueue"
    STEER_IF_ACTIVE = "steer_if_active"


class PromptOutcome(Enum):
    SUBMITTED = "submitted"
    STEERED = "steered"
    STEERING_UNAVAILABLE = "steering_unavailable"
    BLOCKED = "blocked"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class PromptSubmission:
    """Acknowledged submission; its outcome is not a live execution status."""

    prompt_id: str
    outcome: PromptOutcome


@dataclass(frozen=True, slots=True)
class QueuedPrompt:
    """One native input shown by queue inspection."""

    id: str
    status: Literal["running", "queued", "blocked", "failed"]
    text: str


@dataclass(frozen=True, slots=True)
class PromptQueue:
    active: QueuedPrompt | None
    waiting: tuple[QueuedPrompt, ...]


class PromptSubmissionUncertain(KimiServerOperationError):
    """The submission response was lost; retrying could duplicate the prompt."""

    def __init__(self) -> None:
        super().__init__("Prompt submission could not be confirmed.")


class PromptSteeringError(KimiServerOperationError):
    """Submission was acknowledged but the requested steering did not settle."""

    def __init__(self, submission: PromptSubmission, *, uncertain: bool) -> None:
        self.submission = submission
        self.uncertain = uncertain
        super().__init__(
            f"Prompt {submission.prompt_id} was submitted, but steering "
            + ("could not be confirmed." if uncertain else "failed.")
        )


class InteractionResolution(Enum):
    APPLIED = "applied"
    EXPIRED = "expired"


InteractionEnd = Literal["approved", "rejected", "cancelled", "answered", "dismissed"]


@dataclass(frozen=True, slots=True)
class InteractionUpdate:
    session_id: str
    id: str
    request: ApprovalRequest | QuestionRequest | None
    outcome: InteractionEnd | None = None


@dataclass(frozen=True, slots=True)
class InteractionSnapshot:
    """Authoritative pending IDs after a subscription has been accepted."""

    session_id: str
    pending_ids: frozenset[str]


@dataclass(frozen=True, slots=True)
class ServerConnection:
    """Current endpoint for one generation of the managed child."""

    base_url: str
    port: int
    generation: int
    token: str = field(repr=False)


PermissionMode = Literal["manual", "auto", "yolo"]
PendingInteractionKind = Literal["none", "approval", "question"]
GoalControl = Literal["pause", "resume", "cancel"]
GoalStatus = Literal["active", "paused", "blocked", "complete"]
TaskStatus = Literal["running", "completed", "failed", "cancelled"]
TaskKind = Literal["subagent", "bash", "tool"]
SkillSource = Literal["project", "user", "extra", "builtin"]
ToolSource = Literal["builtin", "skill", "mcp"]
PromptMediaKind = Literal["image", "video", "file"]
SessionNoticeKind = Literal["error", "warning"]


@dataclass(frozen=True, slots=True)
class SessionNotice:
    """One safe user-visible notice from the Kimi session event stream."""

    kind: SessionNoticeKind
    message: str
    code: str | None = None
    retryable: bool | None = None


@dataclass(frozen=True, slots=True)
class PromptMedia:
    """One native media item to upload and reference in a prompt."""

    kind: PromptMediaKind
    data: bytes
    name: str
    media_type: str


@dataclass(frozen=True, slots=True)
class PromptContent:
    """Semantic prompt content before Kimi wire encoding."""

    text: str | None = None
    media: tuple[PromptMedia, ...] = ()


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """One exact model alias advertised by the managed server."""

    alias: str
    provider: str
    display_name: str | None
    max_context_size: int
    capabilities: tuple[str, ...]
    support_efforts: tuple[str, ...]
    default_effort: str | None


@dataclass(frozen=True, slots=True)
class SecondaryModelEntry:
    description: str = ""
    effort: str | None = None


@dataclass(frozen=True, slots=True)
class SecondaryModelConfig:
    """Global candidate selection for newly spawned subagents."""

    models: tuple[tuple[str, SecondaryModelEntry], ...] = ()
    providers: tuple[str, ...] = ()
    follow_main: bool = False
    rule: str = ""


@dataclass(frozen=True, slots=True)
class SessionUsage:
    """Usage available through the public server surfaces for a session."""

    input_tokens: int | None
    output_tokens: int | None
    cache_read_tokens: int | None
    cache_creation_tokens: int | None
    context_tokens: int | None
    context_limit: int | None


@dataclass(frozen=True, slots=True)
class SessionProfile:
    """Session profile fields used by bridge controls and inspection."""

    session_id: str
    title: str
    workspace: str
    busy: bool
    pending_interaction: PendingInteractionKind
    model: str
    thinking_effort: str | None
    permission_mode: PermissionMode | None
    plan_mode: bool | None
    usage: SessionUsage


@dataclass(frozen=True, slots=True)
class SessionStatus:
    """Realtime status materialized by kimi-code for one session."""

    busy: bool
    model: str | None
    thinking_effort: str
    permission_mode: PermissionMode | None
    plan_mode: bool
    swarm_mode: bool
    context_tokens: int
    context_limit: int | None


@dataclass(frozen=True, slots=True)
class GoalBudget:
    """Public budget state for one Kimi goal."""

    token_budget: int | None
    turn_budget: int | None
    wall_clock_budget_ms: int | None
    remaining_tokens: int | None
    remaining_turns: int | None
    remaining_wall_clock_ms: int | None
    token_budget_reached: bool
    turn_budget_reached: bool
    wall_clock_budget_reached: bool
    over_budget: bool


@dataclass(frozen=True, slots=True)
class GoalInfo:
    """Authoritative public-v1 state for one Kimi goal."""

    id: str
    objective: str
    completion_criterion: str | None
    status: GoalStatus
    turns_used: int
    tokens_used: int
    wall_clock_ms: int
    budget: GoalBudget
    terminal_reason: str | None


@dataclass(frozen=True, slots=True)
class TaskInfo:
    """One public background task record."""

    id: str
    session_id: str
    kind: TaskKind
    description: str
    status: TaskStatus
    command: str | None
    created_at: Any
    started_at: Any = None
    completed_at: Any = None
    output_preview: str | None = None
    output_bytes: int | None = None
    owner_agent_id: str = "main"
    child_agent_id: str | None = None
    detached: bool = True
    swarm_index: int | None = None
    phase: str | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class TodoItem:
    title: str
    status: Literal["pending", "in_progress", "done"]


@dataclass(frozen=True, slots=True)
class AgentActivity:
    id: str
    status: str
    model: str | None = None
    parent_id: str | None = None
    assignment: str | None = None
    task: TaskInfo | None = None
    todos: tuple[TodoItem, ...] = ()


@dataclass(frozen=True, slots=True)
class GoalActivity:
    objective: str
    status: str


@dataclass(frozen=True, slots=True)
class SessionActivity:
    session_id: str
    agents: tuple[AgentActivity, ...]
    tasks: tuple[TaskInfo, ...]
    goal: GoalActivity | None = None


@dataclass(frozen=True, slots=True)
class ActivityUpdate:
    activity: SessionActivity
    baseline: bool = False


BackgroundOutcome = Literal["backgrounded", "already_background", "ended", "unsupported"]


@dataclass(frozen=True, slots=True)
class SkillInfo:
    """One skill available to a bound session."""

    name: str
    description: str
    source: SkillSource
    path: str
    kind: str | None = None
    disable_model_invocation: bool | None = None


@dataclass(frozen=True, slots=True)
class ToolInfo:
    """One tool resolved for a bound session."""

    name: str
    description: str
    source: ToolSource
    mcp_server_id: str | None = None
    active: bool = True


@dataclass(frozen=True, slots=True)
class WorkspaceInfo:
    id: str
    primary: str
    additional: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class FileContext:
    workspace: WorkspaceInfo
    cwd: str


@dataclass(frozen=True, slots=True)
class WorkspaceFile:
    path: str
    name: str
    kind: str
    size: int | None = None


@dataclass(frozen=True, slots=True)
class FileListing:
    entries: tuple[WorkspaceFile, ...]
    truncated: bool


@dataclass(frozen=True, slots=True)
class FilePreview:
    path: str
    text: str | None
    size: int
    binary: bool
    truncated: bool


@dataclass(frozen=True, slots=True)
class FileDownload:
    name: str
    data: bytes
    media_type: str


@dataclass(frozen=True, slots=True)
class RecordedTurn:
    number: int


@dataclass(frozen=True, slots=True)
class FileChange:
    path: str
    status: str
    additions: int
    deletions: int
    binary: bool = False
    oversize: bool = False


@dataclass(frozen=True, slots=True)
class FileChanges:
    turn: RecordedTurn | None
    recorded: bool
    changes: tuple[FileChange, ...]


@dataclass(frozen=True, slots=True)
class FileDiff:
    text: str | None
    unavailable: Literal["unrecorded", "not_recorded", "missing", "binary", "oversize"] | None = None
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class PlanDocument:
    name: str
    text: str


@dataclass(frozen=True, slots=True)
class PluginInfo:
    id: str
    name: str
    enabled: bool
    state: str
    version: str | None = None
    skill_count: int = 0
    server_count: int = 0


@dataclass(frozen=True, slots=True)
class PluginServer:
    name: str
    runtime_name: str
    enabled: bool
    transport: str


@dataclass(frozen=True, slots=True)
class PluginDetails:
    plugin: PluginInfo
    skills: tuple[str, ...]
    servers: tuple[PluginServer, ...]
    diagnostics: tuple[tuple[str, int], ...]
    tools: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class McpServer:
    id: str
    name: str
    transport: str
    status: str
    tool_count: int


@dataclass(frozen=True, slots=True)
class McpInspection:
    servers: tuple[McpServer, ...]
    auth_statuses: tuple[tuple[str, str], ...]
    tools: tuple[ToolInfo, ...]


@dataclass(frozen=True, slots=True)
class QuotaWindow:
    name: str
    used_ratio: float
    reset_at: datetime | None


@dataclass(frozen=True, slots=True)
class AccountQuota:
    available: bool
    windows: tuple[QuotaWindow, ...] = ()
