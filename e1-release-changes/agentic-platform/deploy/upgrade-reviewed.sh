#!/usr/bin/env bash
# Upgrade an existing release. Caller serializes releases and verifies migration evidence.
set -euo pipefail
release=${1:?release required}
digest=${2:?digest required}
: "${RELEASE_NAMESPACE:?}" "${RELEASE_CONTEXT:?}" "${RELEASE_VALUES:?}" "${SMOKE_URL:?}" "${SMOKE_TOKEN:?}"
if ! [[ "$digest" =~ ^sha256:[a-f0-9]{64}$ ]]; then
    echo "Invalid release digest" >&2
    exit 1
fi
repository_args=()
if [[ -n "${RELEASE_REPOSITORY:-}" ]]; then
    if ! [[ "$RELEASE_REPOSITORY" =~ ^[0-9]{12}\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com/[a-z0-9-]+$ ]]; then
        echo "Invalid ECR repository" >&2
        exit 1
    fi
    repository_args=(--set-string "image.releaseRepository=$RELEASE_REPOSITORY")
fi
target=(--namespace "$RELEASE_NAMESPACE" --kube-context "$RELEASE_CONTEXT")
status=$(helm status "$release" "${target[@]}" -o json)
revision=$(jq -er 'select(.info.status == "deployed") | .version | select(type == "number" and . >= 1)' <<<"$status")
images() {
    helm get manifest "$release" "${target[@]}" "$@" |
        python3 "$(dirname "$0")/verify-image.py" "$release"
}
previous_images=$(images --revision "$revision")
smoke="$(dirname "$0")/smoke-agent.sh"
"$smoke"
case "$(helm version --short)" in
    v3.*) recovery=--atomic ;;
    v4.*) recovery=--rollback-on-failure ;;
    *) echo "Unsupported Helm version" >&2; exit 1 ;;
esac
if ! helm upgrade "$release" k8s/helm/charts/agentic-service "${target[@]}" \
    -f "k8s/helm/values/applications/$release-values.yaml" -f "$RELEASE_VALUES" \
    --set-string namespace="$RELEASE_NAMESPACE" --set-string image.digest="$digest" \
    ${repository_args[@]+"${repository_args[@]}"} "$recovery" --wait --timeout 10m; then
    [[ "$(images)" == "$previous_images" ]]
    "$smoke"
    exit 1
fi
if ! helm get manifest "$release" "${target[@]}" |
    python3 "$(dirname "$0")/verify-image.py" "$release" "$digest" || ! "$smoke"; then
    helm rollback "$release" "$revision" "${target[@]}" --wait --timeout 10m
    [[ "$(images)" == "$previous_images" ]]
    "$smoke"
    exit 1
fi
