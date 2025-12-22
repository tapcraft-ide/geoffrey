"""Pydantic models for the Kubernetes agent chat backend."""
from __future__ import annotations

from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


class ContextPack(BaseModel):
    """Compact snapshot of the cluster context provided to the planner."""

    goal: str
    cluster: Dict[str, Any]
    related_memories: List[Dict[str, Any]] = Field(default_factory=list)
    risk_flags: List[str] = Field(default_factory=list)
    limits: Dict[str, Any] = Field(default_factory=lambda: {"token_budget": 1200})


class PlanRisk(str, Enum):
    DELETE = "delete"
    SCALE_ZERO = "scale_zero"
    SYSTEM_NS = "system_ns"
    SECRETS = "secrets"


class PlanStep(BaseModel):
    id: str
    title: str
    rationale: str
    expected_artifacts: List[str] = Field(default_factory=list)
    risk: List[PlanRisk] = Field(default_factory=list)


class Plan(BaseModel):
    steps: List[PlanStep]
    risks: List[str] = Field(default_factory=list)
    notes: Optional[str] = None


class StepResult(BaseModel):
    cmd: str
    rc: int
    stdout_tail: str
    stderr_tail: str
    success: bool
    started_at: str
    finished_at: str


class Reflection(BaseModel):
    diagnosis: str
    next_cmd: Optional[str] = None
    revise_step: bool = False


class CreateContextInput(BaseModel):
    goal: str
    scope: Dict[str, Any] = Field(default_factory=dict)
    budget: Dict[str, Any] = Field(default_factory=lambda: {"max_tokens": 1200})


class MemoryKind(str, Enum):
    EXPERIENCE = "experience"
    PROCEDURE = "procedure"
    KNOWLEDGE = "knowledge"


class StoreMemoryInput(BaseModel):
    kind: MemoryKind
    key: str
    payload: Dict[str, Any]
    meta: Dict[str, Any] = Field(default_factory=dict)


class ReadMemoryInput(BaseModel):
    query: str
    k: int = 3
    filters: Dict[str, Any] = Field(default_factory=dict)


class AuditEventType(str, Enum):
    PLAN = "plan"
    CMD = "cmd"
    DIFF = "diff"
    LOG = "log"
    ERROR = "error"
    APPROVAL = "approval"
    REFLECT = "reflect"


class AuditEvent(BaseModel):
    id: str
    run_id: str
    user: str
    role: str
    step_id: Optional[str]
    type: AuditEventType
    payload: Dict[str, Any]
    ts: str
    sha_chain: str


class AGEventKind(str, Enum):
    TEXT = "text"
    PLAN = "plan"
    CMD = "cmd"
    DIFF = "diff"
    LOG = "log"
    ERROR = "error"
    APPROVAL = "approval"


class AGEvent(BaseModel):
    id: str
    run_id: str
    kind: AGEventKind
    ts: int
    sender: Literal["agent", "user"]
    body: Dict[str, Any]


class ChatRequest(BaseModel):
    text: str
    scope: Dict[str, Any] = Field(default_factory=dict)


class ChatResponse(BaseModel):
    run_id: str


class ApprovalDecision(BaseModel):
    run_id: str
    step_id: str
    intent: Dict[str, Any]
    decision: Literal["approve", "reject"]


class ToolCLIRequest(BaseModel):
    cmd: str
    timeout: int = 120
    cwd: Optional[str] = None


class ToolCLIResponse(StepResult):
    pass


class MemoryItem(BaseModel):
    id: str
    kind: MemoryKind
    title: str
    summary: str


class ReadMemoryResponse(BaseModel):
    items: List[MemoryItem]


class ToolCreateContextResponse(ContextPack):
    pass
