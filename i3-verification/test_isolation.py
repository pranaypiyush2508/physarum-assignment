"""Offline isolation acceptance checks. Failures identify missing controls.

From the assignment root, with Helm on PATH, run:

    PYTHONPATH=i3-implementation:repos/agentic-platform/src:repos/abca/agent/src \
      repos/agentic-platform/.venv/bin/python -m pytest -q i3-verification/test_isolation.py
"""
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
import yaml

from tenancy import NotFound, TenantLimits, TenantPlatform

ROOT = Path(__file__).resolve().parents[1]
PLATFORM = ROOT / "repos/agentic-platform"
ABCA = ROOT / "repos/abca"
HELM = PLATFORM / "k8s/helm"


@pytest.fixture
def offline_environment(monkeypatch):
    # Only dummy settings. External client methods are replaced at the boundary.
    settings = {
        "AWS_ACCESS_KEY_ID": "test",
        "AWS_SECRET_ACCESS_KEY": "test",
        "AWS_EC2_METADATA_DISABLED": "true",
        "AWS_DEFAULT_REGION": "us-west-2",
        "ENVIRONMENT": "local",
        "PG_DATABASE": "test",
        "PG_CONNECTION_URL": "localhost",
        "PG_USER": "test",
        "PG_READ_ONLY_USER": "test",
        "PG_PASSWORD": "test",
        "PG_READ_ONLY_PASSWORD": "test",
        "MEMORY_PROVIDER": "bedrock_agentcore",
        "BEDROCK_AGENTCORE_MEMORY_ID": "test-memory",
        "KNOWLEDGE_BASE_ID": "test-kb",
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def auth_context():
    from agentic_platform.core.context.request_context import auth_context_var
    from agentic_platform.core.models.auth_models import AgenticPlatformAuth, UserAuth

    def as_user(user, team):
        return auth_context_var.set(
            AgenticPlatformAuth.from_user(UserAuth(user_id=user, groups=[team]))
        )

    return auth_context_var, as_user


def test_session_isolation_for_a_user_in_both_teams(tmp_path):
    platform = TenantPlatform(tmp_path / "tenancy.db", global_tasks=2, tasks_per_user=1, clock=lambda: 0)
    limits = TenantLimits(1, 1, 1, 1, 1)
    platform.provision("team-a", limits, ["shared-user", "alice"])
    platform.provision("team-b", limits, ["shared-user", "bob"])
    platform.put_session("team-a", "shared-user", "same-id", "A")
    platform.put_session("team-b", "shared-user", "same-id", "B")
    assert platform.get_session("team-a", "shared-user", "same-id") == "A"
    assert platform.get_session("team-b", "shared-user", "same-id") == "B"
    with pytest.raises(NotFound):
        platform.get_session("team-b", "bob", "same-id")


@pytest.fixture
def memory_lookup(offline_environment, auth_context):
    from agentic_platform.core.models.memory_models import GetMemoriesRequest
    from agentic_platform.service.memory_gateway.api.get_memory_controller import GetMemoriesController
    from agentic_platform.service.memory_gateway.client.memory.bedrock_agentcore_memory_client import (
        BedrockAgentCoreMemoryClient,
    )

    provider = Mock()
    provider.list_events.return_value = []
    context, as_user = auth_context

    def lookup(user, team):
        token = as_user(user, team)
        try:
            with patch.object(BedrockAgentCoreMemoryClient, "_get_client", return_value=provider):
                GetMemoriesController.get_memories(GetMemoriesRequest(session_id="same-id"))
            return provider.list_events.call_args.kwargs
        finally:
            context.reset(token)

    return lookup


def test_memory_gateway_scopes_provider_request_to_user(memory_lookup):
    assert memory_lookup("alice", "team-a")["actor_id"] == "alice"
    assert memory_lookup("bob", "team-b")["actor_id"] == "bob"


def test_memory_gateway_scopes_provider_request_to_team(memory_lookup):
    first = memory_lookup("shared-user", "team-a")
    second = memory_lookup("shared-user", "team-b")
    fields = ("memory_id", "actor_id", "session_id")
    assert tuple(first[key] for key in fields) != tuple(second[key] for key in fields), (
        "The same user and session use the same provider memory lookup in both team contexts"
    )


def test_retrieval_gateway_applies_verified_team_scope(offline_environment, auth_context):
    from agentic_platform.core.models.api_models import RetrieveRequest
    from agentic_platform.core.models.vectordb_models import VectorSearchRequest
    from agentic_platform.service.retrieval_gateway.api.retrieve_controller import RetrieveController
    from agentic_platform.service.retrieval_gateway.client import kb_client

    provider = Mock()
    provider.retrieve.return_value = {"retrievalResults": []}
    context, as_user = auth_context

    with patch.object(kb_client, "bedrock_client", provider):
        for user, team in (("alice", "team-a"), ("bob", "team-b")):
            token = as_user(user, team)
            try:
                RetrieveController.retrieve(
                    RetrieveRequest(vectorsearch_request=VectorSearchRequest(query="test document"))
                )
            finally:
                context.reset(token)

    assert provider.retrieve.call_count == 2
    first, second = (call.kwargs for call in provider.retrieve.call_args_list)
    filters = [
        call["retrievalConfiguration"]["vectorSearchConfiguration"].get("filter")
        for call in (first, second)
    ]
    separate_bases = first["knowledgeBaseId"] != second["knowledgeBaseId"]
    scoped_filters = all(
        {"equals": {"key": "tenant_id", "value": team}} == condition
        for team, condition in zip(("team-a", "team-b"), filters)
    )
    assert separate_bases or scoped_filters, "Both teams query the same knowledge base without a tenant filter"


def test_secret_configuration_defines_distinct_team_access():
    module = PLATFORM / "infrastructure/modules/irsa/agent.tf"
    stack = PLATFORM / "infrastructure/stacks/platform-eks/main.tf"
    values = yaml.safe_load((HELM / "values/applications/agentic-chat-values.yaml").read_text())
    assert values["serviceAccount"]["irsaConfigKey"]
    assert values["agentSecret"]["configKey"]
    role_source = module.read_text()
    stack_source = stack.read_text()
    shared_role = 'system:serviceaccount:default:*agent-sa' in role_source
    shared_credential = bool(re.search(
        r"agent_secret_arns\s*=\s*\[\s*module\.litellm\.agent_secret_arn\s*\]", stack_source
    ))
    assert not (shared_role or shared_credential), (
        f"Shared agent role trust={shared_role}, shared LiteLLM secret input={shared_credential}"
    )


def test_artifact_deliverer_uses_task_prefix_with_write_only_grant(offline_environment, monkeypatch):
    from workflow.deliverers import deliver

    monkeypatch.setenv("ARTIFACTS_BUCKET_NAME", "test-artifacts")
    s3 = Mock()
    with patch("aws_session.tenant_client", return_value=s3):
        for task_id in ("task-a", "task-b"):
            context = SimpleNamespace(
                config=SimpleNamespace(task_id=task_id),
                agent_result=SimpleNamespace(result_text="Test artifact"),
            )
            deliver("s3", context)

    assert [call.kwargs["Key"] for call in s3.put_object.call_args_list] == [
        "artifacts/task-a/result.md",
        "artifacts/task-b/result.md",
    ]
    source = (ABCA / "cdk/src/constructs/agent-session-role.ts").read_text()
    artifact_statement = source.split("// --- S3 artifact writes:", 1)[1].split("// ---", 1)[0]
    assert re.findall(r"'s3:\w+'", artifact_statement) == ["'s3:PutObject'"]
    assert r"${aws:PrincipalTag/task_id}/*" in artifact_statement
    bucket = (ABCA / "cdk/src/constructs/trace-artifacts-bucket.ts").read_text()
    assert "blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL" in bucket


@pytest.mark.parametrize("team", ["team-a", "team-b"])
def test_chat_chart_renders_an_egress_boundary(team):
    rendered = subprocess.run(
        [
            "helm", "template", "isolation-chat", str(HELM / "charts/agentic-service"),
            "--namespace", team, "-f", str(HELM / "values/applications/agentic-chat-values.yaml"),
            "--set-string", "aws.account=000000000000", "--set-string", "aws.region=us-west-2",
        ],
        check=True, capture_output=True, text=True, timeout=15,
    )
    documents = [item for item in yaml.safe_load_all(rendered.stdout) if item]
    assert any(item["kind"] == "Deployment" and item["metadata"]["namespace"] == team for item in documents)
    policies = [
        item["spec"] for item in documents
        if item["kind"] == "NetworkPolicy" and item["metadata"].get("namespace", team) == team
        and "Egress" in item["spec"].get("policyTypes", [])
    ]
    default_deny = any(
        policy["podSelector"] == {} and not policy.get("egress") for policy in policies
    )
    assert default_deny, f"No default-deny egress policy in the rendered {team} chat chart"
