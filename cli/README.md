# flagvane-cli

Manage Flagvane feature flags from a terminal, or from an AI agent through MCP.
The `flagvane` command and the `flagvane mcp` server are thin clients over the
same management API the console uses, and they offer the same verbs.

## Install

`flagvane-cli` is not published to a package index yet. Run it from a checkout of this repository:

```sh
cd cli
uv sync --frozen
uv run flagvane --help
```

It needs Python 3.13 and uv. It depends on `webbpulse`, which is published only to the WebbPulse
CodeArtifact index, so installing it needs access to that index. The examples below leave out the
`uv run` prefix.

## Sign in

```sh
export FLAGVANE_API_URL=https://api.flagvane.dev
flagvane login
```

`flagvane login` runs the OAuth device flow: it prints a URL and a code, and
waits while you approve in a browser. The session lives in your OS keyring and
refreshes itself. A plaintext keyring backend is refused, so no token is ever
written to a file. `flagvane logout` revokes the session and forgets it, and
`flagvane status` shows whether you are signed in.

In CI, set `FLAGVANE_TOKEN` to a current access token instead. It is used as
given and never stored.

| Variable | Meaning |
|---|---|
| `FLAGVANE_API_URL` | The API base URL. `--api-url` overrides it. |
| `FLAGVANE_ORG` | The org to act in, by id or slug. `--org` overrides it. When neither is set and you belong to one org, that org is used. |
| `FLAGVANE_ISSUER` | The identity issuer. The default is `<api url>/api/auth`. |
| `FLAGVANE_TOKEN` | An access token to use instead of the device login. |

## Commands

```sh
flagvane orgs list
flagvane projects list
flagvane environments list web
flagvane flags list web [--include-archived]
flagvane flags get web new-checkout
flagvane flags create web new-checkout --name "New checkout"
flagvane flags create web theme --name Theme --kind string --variation '"light"' --variation '"dark"'
flagvane flags update web new-checkout --name "New checkout v2" --tag checkout
flagvane flags archive web new-checkout
flagvane flags restore web new-checkout
flagvane flags config web new-checkout production
flagvane flags rollout web new-checkout production 25
flagvane flags toggle web new-checkout production --on
flagvane flags evaluate web new-checkout production --context '{"targetingKey": "user-1"}'
```

Every command accepts `--json` for machine-readable output. A failure prints
the API's message and a hint to stderr, then exits 1. A usage error exits 2.

Writes read the current version themselves, and they retry when someone else
changed the resource first, so no command takes a version.

`rollout` serves the flag's default on variation to the given percentage of
contexts and its default off variation to the rest. It changes only the
fallthrough: targets, rules, prerequisites and the on/off state stay as they
are. A flag that is off stays off until `toggle --on`.

## MCP server

```json
{
  "mcpServers": {
    "flagvane": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/Flagvane/cli", "flagvane", "mcp"],
      "env": { "FLAGVANE_API_URL": "https://api.flagvane.dev" }
    }
  }
}
```

The server runs over stdio and signs in the same way the CLI does, so run
`flagvane login` once first. It offers these tools:

- `list_orgs`, `list_projects`, `list_environments` and `list_flags`
- `get_flag`, `create_flag`, `update_flag`, `archive_flag` and `restore_flag`
- `get_flag_config`, `set_rollout`, `toggle_flag` and `evaluate_flag`

Each tool checks its arguments against the API's limits before sending any
request. A failure returns as a tool error carrying the API's message and a
hint.

## Development

```sh
uv sync --all-groups
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyright
uv run pytest
```
