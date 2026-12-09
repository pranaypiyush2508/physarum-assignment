#!/usr/bin/env bash
set -euo pipefail
: "${STACK:?}" "${COMPUTE_TYPES:?}" "${EXPECTED_ACCOUNT:?}" "${AWS_REGION:?}" "${DEPLOYMENT_PROFILE:?}"
test "$(aws sts get-caller-identity --query Account --output text)" = "$EXPECTED_ACCOUNT"
test -f "$DEPLOYMENT_PROFILE"
unset ABCA_SKIP_BOOTSTRAP_PREFLIGHT ABCA_SKIP_LOG_DELIVERY_PREFLIGHT
stack_id=$(aws cloudformation describe-stacks --stack-name "$STACK" --query 'Stacks[0].StackId' --output text)
cd cdk
ctx=(-c "stackName=$STACK" -c "compute_types=$COMPUTE_TYPES" -c "deploymentProfile=$DEPLOYMENT_PROFILE")
npx tsx scripts/preflight-bootstrap.ts "${ctx[@]}"
node --experimental-strip-types scripts/preflight-log-delivery.ts --check-only "${ctx[@]}"
yarn cdk synth "$STACK" "${ctx[@]}" --output cdk.out --quiet
# This workflow reviews a single application-stack update. A change to any
# sibling (for example the shared network) requires a separate reviewed plan.
siblings=$(jq -er --arg stack "$STACK" '
  [.artifacts | to_entries[] | select(.value.type == "aws:cloudformation:stack" and .key != $stack) | .key]
  | join("\n")' cdk.out/manifest.json)
while IFS= read -r sibling; do
    if [[ -n "$sibling" ]]; then
        yarn cdk diff "$sibling" --app cdk.out --exclusively --method change-set --fail
    fi
done <<<"$siblings"
yarn cdk diff "$STACK" --app cdk.out --exclusively --method change-set
name="release-$GITHUB_RUN_ID-$GITHUB_RUN_ATTEMPT"
yarn cdk deploy "$STACK" --app cdk.out --exclusively --method prepare-change-set --change-set-name "$name" --require-approval never
aws cloudformation describe-change-set --stack-name "$STACK" --change-set-name "$name" > "$RUNNER_TEMP/plan.json"
python3 ../scripts/check-stateful-plan.py "$RUNNER_TEMP/plan.json"
arn=$(jq -er --arg stack "$stack_id" 'select(.StackId == $stack and .Status == "CREATE_COMPLETE" and .ExecutionStatus == "AVAILABLE") | .ChangeSetId' "$RUNNER_TEMP/plan.json")
echo "arn=$arn" >> "$GITHUB_OUTPUT"
echo "stack=$stack_id" >> "$GITHUB_OUTPUT"
echo "Commit $GITHUB_SHA · change set $arn · stack $stack_id" >> "$GITHUB_STEP_SUMMARY"
jq -c '.Changes[]?.ResourceChange | {Action,LogicalResourceId,ResourceType,Replacement}' "$RUNNER_TEMP/plan.json" >> "$GITHUB_STEP_SUMMARY"
echo "Production approval comment: approve $GITHUB_RUN_ID/$GITHUB_RUN_ATTEMPT $arn" >> "$GITHUB_STEP_SUMMARY"
