#!/usr/bin/env bash
# Dedicated synthetic identity, with no parallel work for that identity.
set -euo pipefail
: "${STACK:?}" "${SMOKE_AUTH_TOKEN:?}" "${SMOKE_USER_ID:?}" "${SMOKE_BACKEND:?}"
outputs=$(aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].Outputs')
output() { jq -er --arg key "$1" '.[] | select(.OutputKey == $key) | .OutputValue' <<<"$outputs"; }
api=$(output ApiUrl)
table=$(output UserConcurrencyTableName)
task_table=$(output TaskTableName)
key=$(jq -nc --arg id "$SMOKE_USER_ID" '{user_id:{S:$id}}')
seats() {
    aws dynamodb get-item --consistent-read --table-name "$table" --key "$key" |
        jq -er '(.Item.active_count.N // "0") | tonumber'
}
test "$(seats)" = 0
http=(curl --silent --show-error --fail --max-time 30 --proto '=https' -H "Authorization: $SMOKE_AUTH_TOKEN")
request='{"workflow_ref":"default/agent-v1","task_description":"Reply READY","max_turns":3,"max_budget_usd":1}'
task=$("${http[@]}" -H 'Content-Type: application/json' -H "Idempotency-Key: release-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT-$STACK" \
    --data "$request" "${api%/}/tasks" | jq -er '.data.task_id | select(length > 0)')
limit=${SMOKE_ATTEMPTS:-60}
if ! [[ "$limit" =~ ^[1-9][0-9]?$ ]] || ((limit > 60)); then exit 1; fi
for ((attempt=0; attempt<limit; attempt++)); do
    detail=$("${http[@]}" "${api%/}/tasks/$task")
    status=$(jq -er '.data.status' <<<"$detail")
    case "$status" in
        COMPLETED)
            jq -e --arg backend "$SMOKE_BACKEND" --arg task "$task" \
                '.data | .task_id == $task and .compute_type == $backend and (.agent_heartbeat_at != null)' <<<"$detail" >/dev/null
            task_key=$(jq -nc --arg id "$task" '{task_id:{S:$id}}')
            owner=$(aws dynamodb get-item --consistent-read --table-name "$task_table" --key "$task_key" --query 'Item.user_id.S' --output text)
            test "$owner" = "$SMOKE_USER_ID"
            if [[ "$(seats)" == 0 ]]; then
                echo "Smoke task $task completed on $SMOKE_BACKEND and released capacity" >> "$GITHUB_STEP_SUMMARY"
                exit 0
            fi ;;
        FAILED|CANCELLED|TIMED_OUT|AWAITING_APPROVAL) exit 1 ;;
    esac
    sleep 10
done
echo "Smoke task or seat release timed out" >&2
exit 1
