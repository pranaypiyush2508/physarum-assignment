#!/usr/bin/env bash
set -euo pipefail
: "${SMOKE_URL:?}" "${SMOKE_TOKEN:?}"
session=$(python3 -c 'import uuid; print(uuid.uuid4())')
payload=$(jq -nc --arg id "$session" '{session_id:$id,message:{role:"user",content:[{type:"text",text:("Reply with exactly "+$id)}]}}')
http_code=$(curl --proto '=https' --max-time 20 --silent --show-error --output /dev/null \
    --write-out '%{http_code}' -H 'Content-Type: application/json' --data "$payload" "$SMOKE_URL")
case "$http_code" in
    401|403) ;;
    *) echo "Expected authentication rejection, got HTTP $http_code" >&2; exit 1 ;;
esac
curl --proto '=https' --max-time 60 --silent --show-error --fail \
    -H "Authorization: Bearer $SMOKE_TOKEN" -H 'Content-Type: application/json' \
    --data "$payload" "$SMOKE_URL" |
    jq -e --arg id "$session" '.session_id == $id and .message.role == "assistant" and any(.message.content[]; .type == "text" and .text == $id)' >/dev/null
if [[ -n "${MEMORY_URL:-}" ]]; then
    memory_request=$(jq -nc --arg id "$session" '{session_context:{session_id:$id,messages:[],system_prompt:$id}}')
    post() {
        curl --proto '=https' --max-time 30 --silent --show-error --fail \
            -H "Authorization: Bearer $SMOKE_TOKEN" -H 'Content-Type: application/json' \
            --data "$2" "${MEMORY_URL%/}/$1"
    }
    post upsert-session-context "$memory_request" | jq -e --arg id "$session" '.session_context.session_id == $id' >/dev/null
    post get-session-context "$(jq -nc --arg id "$session" '{session_id:$id}')" |
        jq -e --arg id "$session" 'any(.results[]; .session_id == $id and .system_prompt == $id)' >/dev/null
fi
