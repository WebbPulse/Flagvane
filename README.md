# Flagvane

Feature flags and experiments: a multi-tenant flag service on AWS Lambda with Python and TypeScript SDKs.

## Layout

| Path | What it is |
|---|---|
| `backend/` | FastAPI API on Lambda (uv, ruff, pyright, pytest). `e2e/` holds the deployed-stack suite. |
| `frontend/` | React and Vite console (pnpm, ESLint, Prettier, Vitest). |
| `sdks/python/` | The `flagvane` Python SDK, no runtime dependencies. |
| `sdks/typescript/` | The `flagvane` npm SDK, no runtime dependencies. |
| `terraform/` | DynamoDB table and the API function behind a Lambda Function URL. Workspaces `Flagvane-staging` and `Flagvane-production` read `env/<environment>.tfvars`. |

## Develop

```sh
cd backend && uv sync --frozen && uv run pytest
cd frontend && pnpm install --frozen-lockfile && pnpm test
```

The backend resolves `webbpulse` from the WebbPulse CodeArtifact domain; export `UV_INDEX_CODEARTIFACT_USERNAME=aws` and a CodeArtifact token as `UV_INDEX_CODEARTIFACT_PASSWORD` before syncing.

## Delivery

Pull requests target `staging` and must pass `all-checks-passed`. Merges to `staging` deploy to the staging account and run `e2e (staging)`; a `staging` to `main` release PR deploys production.
