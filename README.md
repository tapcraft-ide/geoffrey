# K8s Agent Chat

Secure, self-hosted chat interface for orchestrating Kubernetes operations through a split-model AI agent. The backend is built with FastAPI and pydantic-ai, streams AG-UI compatible events, and exposes minimal tools (`create_context`, `read_memory`, `store_memory`, `run_cli`). The frontend is a Next.js single-page chat that renders plan cards, command previews, logs, diffs, and approval prompts.

## Features

- **Planner / Executor / Reflector** agents following the split-model strategy (GPT-5 planning & reflection, small model command synthesis).
- **Server-Sent Events** stream using AG-UI semantics for real-time plan, diff, log, error, and approval cards.
- **Host command execution** with denylist enforcement, redaction, and optional working-directory overrides.
- **PostgreSQL persistence** for audit trails and reusable memories, plus Redis hooks for fan-out if desired.
- **Strict security defaults**: CSP headers, CSRF helper, OIDC-ready stubs, policy gating, and secret redaction.
- **Next.js UI** providing one-tap approvals, streaming updates, and namespace awareness.
- **Deployment manifests** for Kubernetes, including RBAC, ingress, and optional toolbox configuration.

## Getting Started

1. **Bootstrap dependencies**

   ```bash
   cd app
   cp .env.example .env
   docker compose -f docker-compose.dev.yml up --build
   ```

2. **Access the services**

   - API: http://localhost:8000
   - UI: http://localhost:3000

3. **Authenticate**

   For local development, export `DEV_API_TOKEN=dev-token` and store it in `localStorage` of your browser console:

   ```javascript
   localStorage.setItem('api_token', 'dev-token');
   ```

## Architecture Overview

```
client (Next.js) ──> FastAPI backend ──> pydantic-ai agents
        │                    │
        │                    ├── tools (run_cli, create_context, read_memory, store_memory)
        │                    ├── PostgreSQL (audits + memories)
        │                    └── SSE (AG-UI event stream)
```

### Execution Loop

1. User posts a goal via `/api/chat`.
2. Backend calls `create_context` and GPT-5 planner generates a plan.
3. Each plan step is synthesized into one command by the small model executor.
4. Commands run directly on the host shell via `run_cli`; diffs/logs stream over SSE.
5. Failures trigger the GPT-5 reflector for diagnosis and remediation suggestions.
6. Successful experiences are persisted via `store_memory`.

## Testing

- FastAPI app exposes `/healthz` and `/readyz` for liveness checks.
- Acceptance tests should verify planning, diff gating, approvals, redaction, audit chaining, and memory reuse scenarios.

## Deployment

Use the manifests in `app/deploy/` for Kubernetes deployments and RBAC. The ingress manifest enforces TLS, CSP, and optional mTLS hooks. Customize images and domains before applying:

```bash
kubectl apply -f app/deploy/rbac.yaml
kubectl apply -f app/deploy/k8s.yaml
kubectl apply -f app/deploy/ingress.yaml
```

## Host Command Execution

`run_cli` executes commands against the server shell (defaulting to `/bin/bash -lc`).
Policy deny-lists and output redaction protect against obviously destructive actions,
but administrators can further constrain execution via environment variables or role-based
access controls. The tool accepts optional working directory overrides for advanced flows
such as editing configuration files or running project-specific scripts.

## Environment Variables

See `.env.example` for the full list, including OIDC settings, model endpoints, execution timeouts, and development stubs.

## License

MIT
