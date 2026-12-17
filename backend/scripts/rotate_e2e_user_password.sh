#!/usr/bin/env bash
set -euo pipefail

if [ "${E2E_ENVIRONMENT:-}" != "staging" ]; then
  echo "::error::E2E_ENVIRONMENT is '${E2E_ENVIRONMENT:-}'; the e2e user's password is set only on staging." >&2
  exit 1
fi
if [ -z "${GITHUB_ENV:-}" ]; then
  echo "::error::GITHUB_ENV must be set." >&2
  exit 1
fi

password=$(openssl rand -base64 32 | tr -d '\n')
echo "::add-mask::${password}"

E2E_USER_PASSWORD="$password" uv run --no-sync python scripts/rotate_e2e_user_password.py

printf 'E2E_USER_PASSWORD=%s\n' "$password" >> "$GITHUB_ENV"
