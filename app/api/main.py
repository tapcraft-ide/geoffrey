"""FastAPI entrypoint for the Kubernetes agent chat backend."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse

from . import agents, policy, security, storage, tools
from .events import AGEventKind, emit_and_log, ensure_run, sse_iterator
from .models import (
    AGEvent,
    ApprovalDecision,
    AuditEvent,
    AuditEventType,
    ChatRequest,
    ChatResponse,
    Plan,
    PlanStep,
    StepResult,
    ToolCLIRequest,
)

app = FastAPI(title="K8s Agent Chat")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[os.environ.get("APP_BASE_URL", "http://localhost:3000")],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

storage_backend: Optional[storage.Storage] = None
planner_agent: Optional[agents.PlannerAgent] = None
executor_agent: Optional[agents.ExecutorAgent] = None
reflector_agent: Optional[agents.ReflectorAgent] = None

AG_TO_AUDIT = {
    AGEventKind.TEXT: AuditEventType.LOG,
    AGEventKind.PLAN: AuditEventType.PLAN,
    AGEventKind.CMD: AuditEventType.CMD,
    AGEventKind.DIFF: AuditEventType.DIFF,
    AGEventKind.LOG: AuditEventType.LOG,
    AGEventKind.ERROR: AuditEventType.ERROR,
    AGEventKind.APPROVAL: AuditEventType.APPROVAL,
}


@app.on_event("startup")
async def startup_event() -> None:
    """Initialise database and agent clients."""

    global storage_backend, planner_agent, executor_agent, reflector_agent
    db_url = os.environ.get("DB_URL", "postgresql+asyncpg://agent:pass@db:5432/agent")
    storage_backend = storage.Storage(db_url)
    await storage_backend.init_models()
    try:
        planner_agent = agents.PlannerAgent()
        executor_agent = agents.ExecutorAgent()
        reflector_agent = agents.ReflectorAgent()
    except RuntimeError:
        planner_agent = None
        executor_agent = None
        reflector_agent = None


@app.get("/", response_class=HTMLResponse)
async def index() -> str:
    """Serve the lightweight chat UI."""

    csp = os.environ.get(
        "CSP",
        "default-src 'none'; connect-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; frame-ancestors 'none'",
    )
    template = """
    <!doctype html>
    <html>
      <head>
        <meta charset='utf-8' />
        <meta http-equiv='Content-Security-Policy' content="{CSP}" />
        <title>K8s Agent Chat</title>
        <style>
          body { font-family: system-ui, sans-serif; background: #0f172a; color: #e2e8f0; margin: 0; }
          .app { max-width: 960px; margin: 0 auto; padding: 2rem; }
          .bubble { margin: 1rem 0; padding: 1rem 1.5rem; border-radius: 1rem; background: #1e293b; }
          .bubble.agent { background: #172554; }
          .bubble.user { background: #0e7490; align-self: flex-end; }
          .cmd { font-family: monospace; background: rgba(15,23,42,0.9); padding: .5rem; border-radius: .5rem; }
          .plan-step { border-left: 3px solid #38bdf8; padding-left: 1rem; margin-bottom: 1rem; }
          .chat { display: flex; flex-direction: column; min-height: 60vh; }
          .composer { display: flex; gap: .5rem; margin-top: 1.5rem; }
          .composer textarea { flex: 1; padding: 0.75rem; border-radius: 0.75rem; border: none; }
          button { background: #38bdf8; color: #0f172a; border: none; padding: 0.75rem 1.25rem; border-radius: 0.75rem; font-weight: 600; cursor: pointer; }
        </style>
      </head>
      <body>
        <div class='app'>
          <header>
            <h1>Kubernetes Agent</h1>
            <p class='status'>Authenticated as dev-user · role operator</p>
          </header>
          <section id='chat' class='chat'></section>
          <form id='composer' class='composer'>
            <textarea id='message' placeholder='Describe your goal'></textarea>
            <button type='submit'>Send</button>
          </form>
        </div>
        <script>
          const form = document.getElementById('composer');
          const textarea = document.getElementById('message');
          const chat = document.getElementById('chat');
          let runId = null;
          form.addEventListener('submit', async (event) => {
            event.preventDefault();
            const text = textarea.value.trim();
            if (!text) return;
            appendBubble('user', text);
            textarea.value = '';
            const resp = await fetch('/api/chat', {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                'Authorization': 'Bearer ' + (localStorage.getItem('api_token') || ''),
              },
              body: JSON.stringify({ text, scope: { namespaces: ['default'] } }),
            });
            const data = await resp.json();
            runId = data.run_id;
            connectStream();
          });

          function appendBubble(sender, html) {
            const div = document.createElement('div');
            div.className = `bubble ${sender}`;
            div.innerHTML = html;
            chat.appendChild(div);
            chat.scrollTop = chat.scrollHeight;
          }

          function renderEvent(evt) {
            if (evt.kind === 'text') {
              appendBubble(evt.sender, evt.body.text);
            } else if (evt.kind === 'plan') {
              const steps = evt.body.steps.map((step, idx) => `<div class='plan-step'><strong>Step ${idx+1}: ${step.title}</strong><p>${step.rationale}</p></div>`).join('');
              appendBubble('agent', `<h3>Plan</h3>${steps}`);
            } else if (evt.kind === 'cmd') {
              appendBubble('agent', `<div class='cmd'>$ ${evt.body.cmd}</div>`);
            } else if (evt.kind === 'diff') {
              appendBubble('agent', `<pre>${evt.body.text}</pre>`);
            } else if (evt.kind === 'log') {
              appendBubble('agent', `<pre>${evt.body.text}</pre>`);
            } else if (evt.kind === 'error') {
              appendBubble('agent', `<div class='cmd' style='border:1px solid #ef4444;color:#ef4444;'>${evt.body.stderr}</div>`);
            } else if (evt.kind === 'approval') {
              appendBubble('agent', `<div>Approval required for ${evt.body.intent.action}</div>`);
            }
          }

          let eventSource = null;
          function connectStream() {
            if (!runId) return;
            if (eventSource) eventSource.close();
            eventSource = new EventSource(`/api/stream?run_id=${runId}`);
            eventSource.onmessage = (event) => {
              try {
                const payload = JSON.parse(event.data);
                renderEvent(payload);
              } catch (err) {
                console.error(err);
              }
            };
          }
        </script>
      </body>
    </html>
    """
    return template.replace("{CSP}", csp)


async def audit_logger(event: AGEvent, session: security.Session) -> None:
    """Persist audit event with hash chain."""

    if storage_backend is None:
        return
    chain = sha_event(event)
    audit = AuditEvent(
        id=event.id,
        run_id=event.run_id,
        user=session.user,
        role=session.role,
        step_id=event.body.get("step_id"),
        type=AG_TO_AUDIT.get(event.kind, AuditEventType.LOG),
        payload=event.body,
        ts=str(event.ts),
        sha_chain=chain,
    )
    await storage_backend.add_audit_event(audit)


def sha_event(event: AGEvent) -> str:
    payload = json.dumps(event.body, sort_keys=True)
    return hashlib.sha256(f"{event.run_id}:{event.id}:{payload}".encode()).hexdigest()


async def orchestrate_run(
    *,
    run_id: str,
    request: ChatRequest,
    session: security.Session,
) -> None:
    if storage_backend is None:
        return
    await emit_and_log(
        run_id=run_id,
        kind=AGEventKind.TEXT,
        sender="agent",
        body={"text": "Planning requested goal…"},
        audit_log=lambda evt: audit_logger(evt, session),
    )
    context = await tools.create_context(
        tools.CreateContextInput(goal=request.text, scope=request.scope),
        storage_backend,
    )
    if planner_agent:
        try:
            plan = await planner_agent.plan(context)
        except Exception as exc:  # pragma: no cover
            plan = Plan(steps=[], risks=[f"planner-error: {exc}"], notes=None)
    else:
        plan = Plan(
            steps=[
                PlanStep(
                    id="s1",
                    title="Run kubectl get pods",
                    rationale="Baseline visibility into namespace state",
                    expected_artifacts=["kubectl output"],
                    risk=[],
                )
            ],
            risks=[],
            notes=None,
        )

    await emit_and_log(
        run_id=run_id,
        kind=AGEventKind.PLAN,
        sender="agent",
        body=plan.model_dump(),
        audit_log=lambda evt: audit_logger(evt, session),
    )

    for step in plan.steps[: min(len(plan.steps), 20)]:
        await emit_and_log(
            run_id=run_id,
            kind=AGEventKind.TEXT,
            sender="agent",
            body={"text": f"Executing {step.id}: {step.title}"},
            audit_log=lambda evt: audit_logger(evt, session),
        )
        command = "kubectl get pods"
        if executor_agent:
            try:
                command = await executor_agent.command(step, {"scope": request.scope})
            except Exception:  # pragma: no cover
                command = "kubectl get pods"
        await emit_and_log(
            run_id=run_id,
            kind=AGEventKind.CMD,
            sender="agent",
            body={"step_id": step.id, "cmd": command},
            audit_log=lambda evt: audit_logger(evt, session),
        )

        if not policy.is_command_allowed(command):
            await emit_and_log(
                run_id=run_id,
                kind=AGEventKind.ERROR,
                sender="agent",
                body={"step_id": step.id, "stderr": "Command blocked by policy", "rc": 1},
                audit_log=lambda evt: audit_logger(evt, session),
            )
            continue

        try:
            result = await tools.run_cli(ToolCLIRequest(cmd=command))
        except Exception as exc:
            await emit_and_log(
                run_id=run_id,
                kind=AGEventKind.ERROR,
                sender="agent",
                body={"step_id": step.id, "stderr": str(exc), "rc": 1},
                audit_log=lambda evt: audit_logger(evt, session),
            )
            continue

        await emit_and_log(
            run_id=run_id,
            kind=AGEventKind.LOG,
            sender="agent",
            body={"step_id": step.id, "text": result.stdout_tail},
            audit_log=lambda evt: audit_logger(evt, session),
        )

    await emit_and_log(
        run_id=run_id,
        kind=AGEventKind.TEXT,
        sender="agent",
        body={"text": "Run complete."},
        audit_log=lambda evt: audit_logger(evt, session),
    )


@app.post("/api/chat", response_model=ChatResponse)
async def chat(
    payload: ChatRequest,
    session: security.Session = Depends(security.get_session),
) -> ChatResponse:
    verify_scope(payload, session)
    run_id = f"run_{uuid.uuid4().hex[:8]}"
    asyncio.create_task(orchestrate_run(run_id=run_id, request=payload, session=session))
    return ChatResponse(run_id=run_id)


def verify_scope(request: ChatRequest, session: security.Session) -> None:
    namespaces = request.scope.get("namespaces", [])
    allowed = set(session.scope.get("namespaces", []))
    if namespaces and not set(namespaces).issubset(allowed):
        raise HTTPException(status_code=403, detail="Namespace outside assigned scope")


@app.get("/api/stream")
async def stream(run_id: Optional[str] = None) -> StreamingResponse:
    run = ensure_run(run_id)
    return StreamingResponse(sse_iterator(run), media_type="text/event-stream")


@app.get("/healthz")
async def healthz() -> Dict[str, str]:
    return {"status": "ok"}


@app.get("/readyz")
async def readyz() -> Dict[str, str]:
    if storage_backend is None:
        raise HTTPException(status_code=503, detail="storage not initialised")
    return {"status": "ready"}


@app.post("/api/approve")
async def approve(
    payload: ApprovalDecision,
    request: Request,
    session: security.Session = Depends(security.require_role("approver", "admin")),
) -> Dict[str, Any]:
    if os.environ.get("SESSION_SECRET"):
        security.verify_csrf(request)
    await emit_and_log(
        run_id=payload.run_id,
        kind=AGEventKind.APPROVAL,
        sender="user",
        body={"step_id": payload.step_id, "decision": payload.decision, "intent": payload.intent},
        audit_log=lambda evt: audit_logger(evt, session),
    )
    return {"ok": True}


@app.post("/tools/run_cli")
async def tool_run_cli(
    payload: ToolCLIRequest,
    session: security.Session = Depends(security.get_session),
) -> StepResult:
    return await tools.run_cli(payload)


@app.post("/tools/create_context")
async def tool_create_context(
    payload: tools.CreateContextInput,
    session: security.Session = Depends(security.get_session),
) -> tools.ToolCreateContextResponse:
    if storage_backend is None:
        raise RuntimeError("Storage not initialized")
    return await tools.create_context(payload, storage_backend)


@app.post("/tools/read_memory")
async def tool_read_memory(
    payload: tools.ReadMemoryInput,
    session: security.Session = Depends(security.get_session),
) -> Dict[str, Any]:
    if storage_backend is None:
        raise RuntimeError("Storage not initialized")
    return await tools.read_memory(payload, storage_backend)


@app.post("/tools/store_memory")
async def tool_store_memory(
    payload: tools.StoreMemoryInput,
    session: security.Session = Depends(security.get_session),
) -> Dict[str, Any]:
    if storage_backend is None:
        raise RuntimeError("Storage not initialized")
    return await tools.store_memory(payload, storage_backend)
