# Flagvane

Flagvane is a hosted feature flag service for development teams. You define flags in a web console, target them per environment, and read them from your app with a Python or TypeScript SDK that evaluates flags locally, so a flag check never makes a network call.

- Boolean, string, number and JSON flags, with targets, rules, prerequisites and percentage rollouts set separately for each environment
- Organizations, projects, environments, members and email invites
- Server and client SDK keys, and an OpenFeature provider in both SDKs
- A command line client that is also an MCP server for AI agents

## Status

- **Live, with new sign-ups closed** while the product is on hold, at [flagvane.dev](https://flagvane.dev), with the API at `https://api.flagvane.dev`.
- **SDKs are published** as `flagvane` on [PyPI](https://pypi.org/project/flagvane/) and [npm](https://www.npmjs.com/package/flagvane).
- **Paid plans are off.** The billing code is in place, but Stripe is disabled in both environments, so checkout answers 503.
- **The CLI is not published.** It runs from a checkout and needs access to WebbPulse's private package index.
- The staging environment is behind an access gate and is not public.

To add a flag to an app, start with the [Python SDK](sdks/python/README.md) or the [TypeScript SDK](sdks/typescript/README.md).

## Layout

| Path | What it is |
|---|---|
| `backend/` | FastAPI API on Lambda. `e2e/` holds the deployed-stack suite. |
| `frontend/` | React and Vite console |
| `cli/` | The `flagvane` command and MCP server ([README](cli/README.md)) |
| `sdks/python/` | The `flagvane` Python SDK, no required runtime dependencies |
| `sdks/typescript/` | The `flagvane` npm SDK, no runtime dependencies |
| `spec/` | The snapshot schema and the conformance cases for flag evaluation |
| `terraform/` | AWS infrastructure. Workspaces `Flagvane-staging` and `Flagvane` read `env/<environment>.tfvars`. |

The API keeps its data in DynamoDB and publishes each environment's flags as a snapshot on S3 and CloudFront, which the SDKs poll.

## Run locally

You need Python 3.13, uv, Node 22 or newer, pnpm, and a DynamoDB Local listening on port 8001. The backend, console and CLI also need read access to WebbPulse's private CodeArtifact packages (`webbpulse` and `@webbpulse/*`), so they cannot be installed without it. The SDKs do not.

uv authenticates through the `keyrings.codeartifact` keyring backend: set `UV_KEYRING_PROVIDER=subprocess` and point your keyringrc at the `WebbPulse-Artifacts/AgentToolkit` profile. pnpm needs a login first:

```sh
aws codeartifact login --tool npm --domain webbpulse --domain-owner 432410731887 --repository npm --namespace webbpulse --region us-west-2 --profile WebbPulse-Artifacts/AgentToolkit >/dev/null 2>&1
```

Never call `aws codeartifact get-authorization-token` in a shell, and never read `~/.npmrc`.

Start the API on port 8000:

```sh
cd backend
uv sync --frozen
export ENVIRONMENT=local AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local
export AWS_DEFAULT_REGION=us-west-2 AWS_ENDPOINT_URL_DYNAMODB=http://127.0.0.1:8001
uv run python scripts/create_local_tables.py
uv run uvicorn app.main:app --port 8000
```

Start the console, which calls `http://localhost:8000` by default:

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm dev
```

Identity is off in a default local run, so you cannot sign in to the local console.

## Test

```sh
cd backend && uv run pytest
cd frontend && pnpm test && pnpm lint && pnpm type-check && pnpm format:check
```

CI also tests both SDKs and the CLI, lints the Terraform and runs an end-to-end suite against a local stack.

## Delivery

Pull requests target `staging` and must pass `all-checks-passed`. Merges to `staging` deploy to the staging account and run `e2e (staging)`; a `staging` to `main` release PR deploys production.

The SDKs release separately, from `v-py-*` and `v-ts-*` tags on `main`.

## License

Everything outside `sdks/` is under the [PolyForm Strict License 1.0.0](LICENSE). The SDKs are under the [Apache License 2.0](sdks/LICENSE).
