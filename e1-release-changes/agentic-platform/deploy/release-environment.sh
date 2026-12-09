#!/usr/bin/env bash
# Intended for an isolated runner with private connectivity to the target EKS cluster and database.
set -euo pipefail
: "${ENVIRONMENT:?}" "${EXPECTED_ACCOUNT:?}" "${AWS_REGION:?}" "${EKS_CLUSTER:?}" "${RELEASE_NAMESPACE:?}"
: "${RELEASE_REPOSITORY:?}" "${RELEASE_DIGEST:?}" "${DEPLOYED_REVISION:?}" "${APPROVED_HEAD:?}" "${PG_DATABASE:?}" "${PG_USER:?}"
: "${PG_WRITER_ENDPOINT:?}" "${PG_READER_ENDPOINT:?}" "${SMOKE_URL:?}" "${SMOKE_TOKEN:?}" "${MEMORY_URL:?}"
case "$ENVIRONMENT" in prod|staging) ;; *) exit 1 ;; esac
test "$(aws sts get-caller-identity --query Account --output text)" = "$EXPECTED_ACCOUNT"
cluster_id=$(aws eks describe-cluster --name "$EKS_CLUSTER" --region "$AWS_REGION" --query cluster.arn --output text)
test "$cluster_id" = "arn:aws:eks:$AWS_REGION:$EXPECTED_ACCOUNT:cluster/$EKS_CLUSTER"
if [[ "$ENVIRONMENT" == prod ]]; then
    test "${STAGING_CLUSTER_ID:?}" != "$cluster_id"
    test "${STAGING_DB_WRITER:?}" != "$PG_WRITER_ENDPOINT"
fi
export RELEASE_CONTEXT="release-$ENVIRONMENT"
export KUBECONFIG="$RUNNER_TEMP/kubeconfig"
aws eks update-kubeconfig --name "$EKS_CLUSTER" --region "$AWS_REGION" --alias "$RELEASE_CONTEXT"
config=$(kubectl -n "$RELEASE_NAMESPACE" get configmap agentic-platform-config -o json)
jq -e --arg db "$PG_WRITER_ENDPOINT" --arg region "$AWS_REGION" --arg account "$EXPECTED_ACCOUNT" \
  '.data | .PG_WRITER_ENDPOINT == $db and .AWS_DEFAULT_REGION == $region and .AWS_ACCOUNT_ID == $account
   and (.AGENT_ROLE_ARN | length > 0) and (.AGENT_LITELLM_SECRET_ARN | length > 0)' <<<"$config" >/dev/null
export RELEASE_VALUES="k8s/helm/values/releases/$ENVIRONMENT.yaml"
test -f "$RELEASE_VALUES"
export PG_READ_ONLY_USER="$PG_USER"
export PYTHONPATH="$PWD"
export PATH="$PWD/.venv/bin:$PATH"
# Validate the previous workload before changing the schema.
previous=$(helm status agentic-chat -n "$RELEASE_NAMESPACE" -o json | jq -er 'select(.info.status == "deployed") | .version')
# Tie the running app to the old checkout exercised by the database rehearsal.
registry=${RELEASE_REPOSITORY%%.*}
repo_name=${RELEASE_REPOSITORY#*/}
region_part=${RELEASE_REPOSITORY#*.dkr.ecr.}
registry_region=${region_part%%.*}
old_digest=$(aws ecr describe-images --registry-id "$registry" --region "$registry_region" \
    --repository-name "$repo_name" --image-ids "imageTag=${DEPLOYED_SHA:?}" --query 'imageDetails[0].imageDigest' --output text)
installed=$(helm get manifest agentic-chat -n "$RELEASE_NAMESPACE" | python deploy/verify-image.py agentic-chat "$old_digest")
grep -Fx -- "$RELEASE_REPOSITORY@$old_digest" <<<"$installed" >/dev/null
deploy/smoke-agent.sh
python deploy/migrate-reviewed.py "$DEPLOYED_REVISION" "$APPROVED_HEAD"
deploy/upgrade-reviewed.sh agentic-chat "$RELEASE_DIGEST"
if [[ "$ENVIRONMENT" == staging ]]; then
    helm rollback agentic-chat "$previous" -n "$RELEASE_NAMESPACE" --wait --timeout 10m
    deploy/smoke-agent.sh
    deploy/upgrade-reviewed.sh agentic-chat "$RELEASE_DIGEST"
fi
{
    echo "cluster=$cluster_id"
    echo "database=$PG_WRITER_ENDPOINT"
} >> "$GITHUB_OUTPUT"
