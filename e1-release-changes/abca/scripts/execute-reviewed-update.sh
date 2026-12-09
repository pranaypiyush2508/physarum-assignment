#!/usr/bin/env bash
# Inputs come from the protected job's approved plan record.
set -euo pipefail
: "${AWS_REGION:?}" "${EXPECTED_ACCOUNT:?}" "${APPROVED_STACK_ID:?}" "${APPROVED_CHANGE_SET_ARN:?}"
export AWS_REGION
account=$(aws sts get-caller-identity --query Account --output text)
test "$account" = "$EXPECTED_ACCOUNT"
plan=$(aws cloudformation describe-change-set --change-set-name "$APPROVED_CHANGE_SET_ARN")
jq -e --arg arn "$APPROVED_CHANGE_SET_ARN" --arg stack "$APPROVED_STACK_ID" \
  --arg account "$account" --arg region "$AWS_REGION" '
  .ChangeSetId == $arn and .StackId == $stack and
  (.StackId | split(":") | .[2:5] == ["cloudformation", $region, $account]) and
  .Status == "CREATE_COMPLETE" and .ExecutionStatus == "AVAILABLE"
' <<<"$plan" >/dev/null
aws cloudformation execute-change-set --change-set-name "$APPROVED_CHANGE_SET_ARN"
aws cloudformation wait stack-update-complete --stack-name "$APPROVED_STACK_ID"
