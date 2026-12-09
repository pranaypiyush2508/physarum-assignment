#!/usr/bin/env bash
# GitHub supplies the review record. Bind it to this attempt and candidate.
set -euo pipefail
: "${GH_TOKEN:?}" "${CANDIDATE:?}" "${GITHUB_ACTOR:?}" "${GITHUB_TRIGGERING_ACTOR:?}"
gh api "repos/$GITHUB_REPOSITORY/environments/production" |
    jq -e 'any(.protection_rules[]; .type == "required_reviewers" and .prevent_self_review == true and (.reviewers | length > 0))' >/dev/null
record="approve $GITHUB_RUN_ID/$GITHUB_RUN_ATTEMPT $CANDIDATE"
gh api "repos/$GITHUB_REPOSITORY/actions/runs/$GITHUB_RUN_ID/approvals" |
    jq -e --arg record "$record" --arg actor "$GITHUB_ACTOR" --arg trigger "$GITHUB_TRIGGERING_ACTOR" '
        any(.[]; .state == "approved" and .comment == $record and .user.type == "User"
            and (.user.login | type == "string" and length > 0)
            and .user.login != $actor and .user.login != $trigger
            and any(.environments[]; .name == "production"))
    ' >/dev/null
