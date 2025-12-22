"""Agent orchestration built on pydantic-ai."""
from __future__ import annotations

import os
from typing import Any, Dict

try:
    from pydantic_ai import Agent
except ImportError:  # pragma: no cover - optional dependency
    Agent = None  # type: ignore

from .models import (
    ContextPack,
    Plan,
    PlanStep,
    Reflection,
    StepResult,
)


PLANNER_PROMPT = (
    "You are the Planner. Given a ContextPack JSON, output a compact Plan as JSON "
    "with fields {steps:[{id,title,rationale,expected_artifacts,risk[]}], risks[], notes?}. "
    "Keep total output ≤ 300 tokens. Prefer idempotent Kubernetes flows, and Helm/Kustomize if present. "
    "Avoid deletions unless the goal explicitly asks. Never include prose outside JSON."
)

EXECUTOR_PROMPT = (
    "You are the CLI Synthesizer. Given ONE plan step and minimal context, output "
    "ONE safe shell command only (no explanations). Prefer 'kubectl diff' or '--dry-run=server' "
    "before 'apply/patch/replace'. Be idempotent where possible. Output must be a single line command."
)

REFLECTOR_PROMPT = (
    "You are the Reflector. Analyze the failure succinctly (≤40 tokens). "
    "Return a JSON: { diagnosis: string, next_cmd?: string, revise_step?: boolean }. "
    "If the step design is wrong, set revise_step=true and propose a short fix."
)


class PlannerAgent:
    def __init__(self) -> None:
        if Agent is None:  # pragma: no cover
            raise RuntimeError("pydantic-ai must be installed to use PlannerAgent")
        self.agent = Agent(PLANNER_PROMPT, model="gpt-5")

    async def plan(self, context: ContextPack) -> Plan:
        result = await self.agent.run(context.model_dump())
        return Plan.model_validate(result.data)


class ExecutorAgent:
    def __init__(self) -> None:
        if Agent is None:
            raise RuntimeError("pydantic-ai must be installed to use ExecutorAgent")
        small_endpoint = os.environ.get("SMALL_MODEL_ENDPOINT", "local-llm")
        self.agent = Agent(EXECUTOR_PROMPT, model=small_endpoint)

    async def command(self, step: PlanStep, context: Dict[str, Any]) -> str:
        payload = {"step": step.model_dump(), "context": context}
        result = await self.agent.run(payload)
        return result.output_text.strip()


class ReflectorAgent:
    def __init__(self) -> None:
        if Agent is None:
            raise RuntimeError("pydantic-ai must be installed to use ReflectorAgent")
        self.agent = Agent(REFLECTOR_PROMPT, model="gpt-5")

    async def reflect(
        self,
        *,
        step: PlanStep,
        result: StepResult,
        context: Dict[str, Any],
    ) -> Reflection:
        payload = {
            "step": step.model_dump(),
            "result": result.model_dump(),
            "context": context,
        }
        response = await self.agent.run(payload)
        return Reflection.model_validate(response.data)
