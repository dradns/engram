#!/usr/bin/env bash
# First-admin bootstrap and API-key helper for the PoC (source, do not run).
#
# Engram's setup endpoint exists only while no active admin does; the API key
# is what REST and MCP use afterwards. The key is written to $API_KEY_FILE
# (mode 600) so the other scripts stay non-interactive and reproducible.

# ensure_api_key prints the API key, creating the admin account and one key on
# first use. It is idempotent: an existing key file wins, and setup answers 404
# once an admin exists, which is not an error here.
ensure_api_key() {
  if [[ -s "$API_KEY_FILE" ]]; then
    cat "$API_KEY_FILE"
    return 0
  fi

  local jar="$WORKDIR/cookies.txt" csrf code body key
  rm -f "$jar"
  mkdir -p "$(dirname "$API_KEY_FILE")"

  curl -fsS -c "$jar" -o /dev/null "$ENGRAM_URL/api/v1/auth/session"
  csrf=$(awk '$6 == "csrf_double" {print $7}' "$jar")
  [[ -n "$csrf" ]] || { echo "no csrf_double cookie from /api/v1/auth/session" >&2; return 1; }

  body=$(printf '{"username":"%s","email":"%s","display_name":"PoC Admin","password":"%s"}' \
    "$ENGRAM_ADMIN_USER" "$ENGRAM_ADMIN_EMAIL" "$ENGRAM_ADMIN_PASSWORD")
  code=$(curl -sS -b "$jar" -c "$jar" -o "$WORKDIR/setup.json" -w '%{http_code}' \
    -X POST "$ENGRAM_URL/api/v1/auth/setup" \
    -H 'Content-Type: application/json' -H "X-CSRF-Token: $csrf" -d "$body")
  case "$code" in
    200) echo "created first admin $ENGRAM_ADMIN_USER" >&2 ;;
    404) echo "admin already exists, skipping setup" >&2 ;;
    *)   echo "setup failed: HTTP $code $(cat "$WORKDIR/setup.json")" >&2; return 1 ;;
  esac

  code=$(curl -sS -b "$jar" -c "$jar" -o "$WORKDIR/login.json" -w '%{http_code}' \
    -X POST "$ENGRAM_URL/api/v1/auth/login" \
    -H 'Content-Type: application/json' -H "X-CSRF-Token: $csrf" \
    -d "$(printf '{"username":"%s","password":"%s"}' "$ENGRAM_ADMIN_USER" "$ENGRAM_ADMIN_PASSWORD")")
  [[ "$code" == "200" ]] || { echo "login failed: HTTP $code $(cat "$WORKDIR/login.json")" >&2; return 1; }

  csrf=$(curl -fsS -b "$jar" "$ENGRAM_URL/api/v1/auth/session" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["csrf_token"])')

  body='{"name":"migration-poc","scopes":["read","write","review","keys"]}'
  code=$(curl -sS -b "$jar" -o "$WORKDIR/key.json" -w '%{http_code}' \
    -X POST "$ENGRAM_URL/api/v1/keys" \
    -H 'Content-Type: application/json' -H "X-CSRF-Token: $csrf" -d "$body")
  [[ "$code" == "201" ]] || { echo "create key failed: HTTP $code $(cat "$WORKDIR/key.json")" >&2; return 1; }
  key=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["plaintext"])' "$WORKDIR/key.json")

  umask 077
  printf '%s\n' "$key" >"$API_KEY_FILE"
  printf '%s\n' "$key"
}

# api_get / api_post wrap curl with the bearer key.
api_get() {  # api_get <path>
  curl -fsS -H "Authorization: Bearer $(ensure_api_key)" "$ENGRAM_URL$1"
}

api_post_json() {  # api_post_json <path> <json>
  curl -fsS -H "Authorization: Bearer $(ensure_api_key)" \
    -H 'Content-Type: application/json' -X POST "$ENGRAM_URL$1" -d "$2"
}
