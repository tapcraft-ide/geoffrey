"""Implementation of the host command utilities and memory helpers."""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any, Dict

from fastapi import HTTPException

from .models import (
    CreateContextInput,
    ReadMemoryInput,
    StepResult,
    StoreMemoryInput,
    ToolCLIRequest,
    ToolCLIResponse,
    ToolCreateContextResponse,
)
from .policy import is_command_allowed, redact
from .storage import Storage


async def run_cli(request: ToolCLIRequest) -> ToolCLIResponse:
    cmd = request.cmd.strip()
    if not cmd:
        raise HTTPException(status_code=400, detail="Command cannot be empty")
    if not is_command_allowed(cmd):
        raise HTTPException(status_code=400, detail="Command rejected by policy")

    shell = os.environ.get("AGENT_SHELL", os.environ.get("SHELL", "/bin/bash"))
    start_ts = time.time()
    try:
        proc = await asyncio.create_subprocess_exec(
            shell,
            "-lc",
            cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=request.cwd,
            env=os.environ.copy(),
        )
    except FileNotFoundError as exc:  # pragma: no cover
        raise HTTPException(status_code=500, detail=f"Shell unavailable: {exc}") from exc

    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=request.timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise HTTPException(status_code=504, detail="Command timed out")

    stdout_tail = stdout.decode(errors="ignore")[-2000:]
    stderr_tail = stderr.decode(errors="ignore")[-2000:]
    finish_ts = time.time()
    return ToolCLIResponse(
        cmd=cmd,
        rc=proc.returncode or 0,
        stdout_tail=redact(stdout_tail),
        stderr_tail=redact(stderr_tail),
        success=(proc.returncode or 0) == 0,
        started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(start_ts)),
        finished_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(finish_ts)),
    )


async def create_context(input_data: CreateContextInput, storage: Storage) -> ToolCreateContextResponse:
    memories = await storage.list_memories(query=input_data.goal, k=input_data.budget.get("max_tokens", 1200) // 400)
    return ToolCreateContextResponse(
        goal=input_data.goal,
        cluster={"scope": input_data.scope},
        related_memories=[item.model_dump() for item in memories],
        risk_flags=[],
        limits={"token_budget": min(1200, input_data.budget.get("max_tokens", 1200))},
    )


async def read_memory(input_data: ReadMemoryInput, storage: Storage) -> Dict[str, Any]:
    items = await storage.list_memories(query=input_data.query, k=input_data.k)
    return {"items": [item.model_dump() for item in items]}


async def store_memory(input_data: StoreMemoryInput, storage: Storage) -> Dict[str, Any]:
    summary = input_data.meta.get("summary") or input_data.key
    memory_id = await storage.add_memory(input_data, summary)
    return {"ok": True, "id": memory_id}
