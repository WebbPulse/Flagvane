# Flagvane

Feature flags and experiments: a multi-tenant flag service on AWS Lambda with Python and TypeScript SDKs.

## Layout

| Path | What it is |
|---|---|
| `backend/` | FastAPI API on Lambda (uv, ruff, pyright, pytest). `e2e/` holds the deployed-stack suite. |
| `frontend/` | React and Vite console (pnpm, ESLint, Prettier, Vitest). |
| `sdks/python/` | The `flagvane` Python SDK, no runtime dependencies. |
| `sdks/typescript/` | The `flagvane` npm SDK, no runtime dependencies. |
| `terraform/` | DynamoDB tables and the API function behind an API Gateway HTTP API with a JWT authorizer on `/v1/orgs`. Workspaces `Flagvane-staging` and `Flagvane` read `env/<environment>.tfvars`. |

## Develop

```sh
cd backend && uv sync --frozen && uv run pytest
cd frontend && pnpm install --frozen-lockfile && pnpm test
```

The backend resolves `webbpulse` from the WebbPulse CodeArtifact domain. uv authenticates through the `keyrings.codeartifact` keyring backend: set `UV_KEYRING_PROVIDER=subprocess` and point your keyringrc at the `WebbPulse-Artifacts/AgentToolkit` profile. The frontend resolves `@webbpulse/*` after `aws codeartifact login --tool npm --domain webbpulse --domain-owner 432410731887 --repository npm --namespace webbpulse --region us-west-2 --profile WebbPulse-Artifacts/AgentToolkit >/dev/null 2>&1`. Never call `aws codeartifact get-authorization-token` in a shell, and never read `~/.npmrc`.

## Delivery

Pull requests target `staging` and must pass `all-checks-passed`. Merges to `staging` deploy to the staging account and run `e2e (staging)`; a `staging` to `main` release PR deploys production.
