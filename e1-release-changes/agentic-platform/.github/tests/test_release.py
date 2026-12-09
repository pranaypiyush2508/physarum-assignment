"""Local gate tests. AWS, Helm and HTTP responses are synthetic and all writes are logged."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]
DIGEST = "sha256:" + "a" * 64
ACCOUNT = "123456789012"
FAKE = r"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
case = os.environ["CASE"]
log = Path(os.environ["LOG"])
old = log.read_text()
with log.open("a") as stream:
    print(name, *args, file=stream)
if name == "helm":
    if args[0] == "status":
        print(json.dumps(dict(version=7,info=dict(status="deployed"))))
    elif args[0] == "get":
        installed = "helm upgrade " in old and "helm rollback " not in old and case != "readiness"
        digest = os.environ["RELEASE_DIGEST"] if installed and case != "wrong-image" else "sha256:" + "b"*64
        image = "fixture:latest" if case == "mutable" else "fixture@" + digest
        print(json.dumps(dict(kind="Deployment", metadata=dict(name="agentic-chat"),
            spec=dict(template=dict(spec=dict(containers=[dict(name="agentic-service", image=image)]))))))
    elif args[0] == "version":
        print("v4.3.1" if case=="helm4" else "v3.18.0")
    elif args[0] == "upgrade" and case == "readiness":
        sys.exit(1)
    elif args[0] == "rollback" and case == "rollback-failure":
        sys.exit(1)
elif name == "curl":
    data = json.loads(args[args.index("--data")+1])
    if "--write-out" in args:
        print("200" if case == "public-route" else "401")
        sys.exit(0)
    if args[-1].endswith("upsert-session-context"):
        print(json.dumps({"session_context": data["session_context"]}))
        sys.exit(0)
    if args[-1].endswith("get-session-context"):
        session = data["session_id"]
        wrong = case == "stale-memory" and "helm upgrade " in old and "helm rollback " not in old
        print(json.dumps({"results":[{"session_id":session,"system_prompt":"stale" if wrong else session}]}))
        sys.exit(0)
    session = data["session_id"]
    unhealthy = case in ("bad-smoke","rollback-failure") and "helm upgrade " in old and "helm rollback " not in old
    print(json.dumps(dict(session_id=session, message=dict(role="assistant", content=[
        dict(type="text", text="wrong" if unhealthy or case=="bad-baseline" else session)]))))
"""


class ReleaseGates(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.log = self.tmp / "calls"
        self.log.touch()
        for name in ("helm", "curl"):
            executable = self.tmp / name
            executable.write_text(FAKE)
            executable.chmod(0o755)

    def invoke(self, script, args, case, **overrides):
        self.log.write_text("")
        env = dict(
            os.environ,
            CASE=case,
            PATH=str(self.tmp) + ":" + os.environ["PATH"],
            LOG=str(self.log),
            RELEASE_DIGEST=DIGEST,
            RELEASE_NAMESPACE="staging",
            RELEASE_CONTEXT="fixture",
            RELEASE_VALUES="fixture.yaml",
            SMOKE_TOKEN="synthetic",
            MEMORY_URL="https://fixture.invalid/memory",
            SMOKE_URL="https://fixture.invalid/invoke",
        )
        env.update(overrides)
        result = subprocess.run(
            [str(ROOT / script), *args],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
        )
        return result.returncode, self.log.read_text()

    def test_ecr_service_inventory(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/ecr-push.yml").read_text())[
            "jobs"
        ]
        discover = next(
            step["run"]
            for step in jobs["discover"]["steps"]
            if step.get("id") == "services"
        )
        output = self.tmp / "outputs"
        env = dict(os.environ, GITHUB_OUTPUT=str(output), GITHUB_REF="refs/heads/main")
        subprocess.run([sys.executable, "-c", discover], cwd=ROOT, env=env, check=True)
        matrix = json.loads(output.read_text().removeprefix("matrix="))["include"]
        expected = {
            str(p) for p in (ROOT / "src/agentic_platform").glob("*/*/Dockerfile")
        }
        found = {
            str(
                ROOT
                / "src/agentic_platform"
                / x["kind"]
                / x["service"].replace("-", "_")
                / "Dockerfile"
            )
            for x in matrix
        }
        self.assertEqual(found, expected)
        self.assertTrue(found)
        env["GITHUB_REF"] = "refs/heads/topic"
        self.assertNotEqual(
            subprocess.run(
                [sys.executable, "-c", discover], cwd=ROOT, env=env, capture_output=True
            ).returncode,
            0,
        )

    def test_ecr_publishes_only_verified_build_digest(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/ecr-push.yml").read_text())[
            "jobs"
        ]
        publish = next(
            step["run"]
            for step in jobs["publish"]["steps"]
            if step.get("name") == "Publish and verify image digest"
        )
        work = self.tmp / "checkout"
        dockerfile = Path("src/agentic_platform/agent/agentic_chat/Dockerfile")
        (work / dockerfile).parent.mkdir(parents=True)
        (work / dockerfile).touch()
        (work / "deploy").mkdir()
        shutil.copy(ROOT / "deploy/build-container.sh", work / "deploy")
        fake = self.tmp / "aws"
        fake.write_text("""#!/bin/sh
case "$1 $2" in
 "sts get-caller-identity") echo 123456789012 ;;
 "ecr describe-images") echo "$REMOTE_DIGEST" ;;
 "ecr describe-repositories") echo "123456789012.dkr.ecr.us-east-1.amazonaws.com/agentic-platform-agentic-chat" ;;
 "ecr get-login-password") echo fixture ;;
 *) exit 1 ;;
esac
""")
        fake.chmod(0o755)
        fake = self.tmp / "docker"
        fake.write_text("""#!/bin/sh
case "$1" in
 login) cat >/dev/null ;;
 buildx) printf '{"containerimage.digest":"%s"}' "$DIGEST" > "$BUILD_METADATA_FILE" ;;
 *) exit 1 ;;
esac
""")
        fake.chmod(0o755)
        for case, remote in (("wrong", "sha256:" + "b" * 64), ("healthy", DIGEST)):
            with self.subTest(case=case):
                env = dict(
                    os.environ,
                    PATH=str(self.tmp) + ":" + os.environ["PATH"],
                    SERVICE="agentic-chat",
                    KIND="agent",
                    AWS_REGION="us-east-1",
                    GITHUB_SHA="f" * 40,
                    RUNNER_TEMP=str(self.tmp),
                    REMOTE_DIGEST=remote,
                    DIGEST=DIGEST,
                )
                result = subprocess.run(
                    ["bash", "-c", publish],
                    cwd=work,
                    env=env,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(
                    result.returncode == 0, case == "healthy", result.stderr
                )
                self.assertEqual((work / "image.json").exists(), case == "healthy")
                if case == "healthy":
                    self.assertEqual(
                        json.loads((work / "image.json").read_text())["digest"], DIGEST
                    )

    def test_platform_recovery_boundary(self):
        for case in (
            "healthy",
            "helm4",
            "mutable",
            "bad-baseline",
            "public-route",
            "stale-memory",
            "bad-digest",
            "readiness",
            "bad-smoke",
            "wrong-image",
            "rollback-failure",
        ):
            with self.subTest(case=case):
                code, calls = self.invoke(
                    "deploy/deploy-application.sh",
                    ["agentic-chat", "agent"],
                    case,
                    RELEASE_DIGEST="garbage" if case == "bad-digest" else DIGEST,
                )
                self.assertEqual(code == 0, case in ("healthy", "helm4"), calls)
                upgraded = case not in (
                    "mutable",
                    "bad-baseline",
                    "bad-digest",
                    "public-route",
                )
                self.assertEqual("helm upgrade " in calls, upgraded)
                if upgraded:
                    self.assertIn(
                        ("--rollback-on-failure" if case == "helm4" else "--atomic")
                        + " --wait",
                        calls,
                    )
                    self.assertIn("image.digest=" + DIGEST, calls)
                self.assertEqual(
                    "helm rollback agentic-chat 7" in calls,
                    case
                    in ("bad-smoke", "wrong-image", "rollback-failure", "stale-memory"),
                )
                if case == "bad-smoke":
                    self.assertTrue(calls.splitlines()[-1].startswith("curl "))

    def test_legacy_helm_failure_propagates(self):
        code, calls = self.invoke(
            "deploy/deploy-application.sh",
            ["agentic-chat", "agent"],
            "readiness",
            RELEASE_DIGEST="",
        )
        self.assertNotEqual(code, 0)
        self.assertIn("helm upgrade", calls)

    def test_helm_renders_reviewed_digest(self):
        args = [
            "helm",
            "template",
            "agentic-chat",
            "k8s/helm/charts/agentic-service",
            "-f",
            "k8s/helm/values/applications/agentic-chat-values.yaml",
            "--namespace",
            "staging",
            "--set-string",
            "aws.account=" + ACCOUNT,
            "--set-string",
            "aws.region=us-east-1",
        ]
        for value in (None, DIGEST, "invalid"):
            with self.subTest(digest=value):
                options = ["--set-string", "image.digest=" + value] if value else []
                result = subprocess.run(
                    args + options, cwd=ROOT, capture_output=True, text=True
                )
                self.assertEqual(result.returncode == 0, value != "invalid")
                if result.returncode == 0:
                    deploy = next(
                        doc
                        for doc in yaml.safe_load_all(result.stdout)
                        if doc and doc["kind"] == "Deployment"
                    )
                    self.assertEqual(deploy["metadata"]["namespace"], "staging")
                    self.assertEqual(
                        deploy["spec"]["template"]["spec"]["containers"][0]["image"],
                        f"{ACCOUNT}.dkr.ecr.us-east-1.amazonaws.com/agentic-platform-agentic-chat"
                        + ("@" + value if value else ":latest"),
                    )

    def test_db_report_requires_executed_probes(self):
        first = '<testcase name="test_owner_can_read_and_update_own_session"/>'
        second = '<testcase name="test_attacker_cannot_read_victim_memories"/>'
        for case, body in {
            "healthy": first + second,
            "empty": "",
            "missing": first,
            "skipped": first + second + "<testcase><skipped/></testcase>",
            "failed": first + second + "<testcase><failure/></testcase>",
        }.items():
            with self.subTest(case=case):
                report = self.tmp / "report.xml"
                report.write_text("<testsuite>" + body + "</testsuite>")
                result = subprocess.run(
                    ["python3", "deploy/check-db-report.py", str(report)],
                    cwd=ROOT,
                    capture_output=True,
                )
                self.assertEqual(result.returncode == 0, case == "healthy")

    def test_review_must_match_candidate_attempt_environment_and_reviewer(self):
        gh = self.tmp / "gh"
        gh.write_text("""#!/bin/sh
case "$2" in
  */environments/production) cat "$RULE_FIXTURE" ;;
  */approvals) cat "$REVIEW_FIXTURE" ;;
  *) exit 1 ;;
esac
""")
        gh.chmod(0o755)
        for case in (
            "approved",
            "missing",
            "rejected",
            "other candidate",
            "previous attempt",
            "self approved",
            "rerunner approved",
            "bot",
            "staging only",
            "unprotected",
            "self review enabled",
        ):
            with self.subTest(case=case):
                review = {
                    "comment": "approve 9/2 reviewed-candidate",
                    "state": "approved",
                    "user": {"type": "User", "login": "owner"},
                    "environments": [{"name": "production"}],
                }
                if case == "rejected":
                    review["state"] = "rejected"
                if case == "other candidate":
                    review["comment"] = "approve 9/2 other"
                if case == "previous attempt":
                    review["comment"] = "approve 9/1 reviewed-candidate"
                if case == "self approved":
                    review["user"]["login"] = "requester"
                if case == "rerunner approved":
                    review["user"]["login"] = "rerunner"
                if case == "bot":
                    review["user"]["type"] = "Bot"
                if case == "staging only":
                    review["environments"][0]["name"] = "staging"
                rules = self.tmp / "rules.json"
                rule = {
                    "type": "required_reviewers",
                    "prevent_self_review": case != "self review enabled",
                    "reviewers": [{"type": "Team"}],
                }
                rules.write_text(
                    json.dumps(
                        {"protection_rules": [] if case == "unprotected" else [rule]}
                    )
                )
                fixture = self.tmp / "review.json"
                fixture.write_text(json.dumps([] if case == "missing" else [review]))
                code, _ = self.invoke(
                    ".github/verify-release-review.sh",
                    [],
                    case,
                    GH_TOKEN="fixture",
                    CANDIDATE="reviewed-candidate",
                    GITHUB_ACTOR="requester",
                    GITHUB_TRIGGERING_ACTOR="rerunner",
                    GITHUB_REPOSITORY="fixture/repo",
                    GITHUB_RUN_ID="9",
                    GITHUB_RUN_ATTEMPT="2",
                    REVIEW_FIXTURE=str(fixture),
                    RULE_FIXTURE=str(rules),
                )
                self.assertEqual(code == 0, case == "approved")

    def test_production_requires_staging_and_exact_candidate(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())[
            "jobs"
        ]
        self.assertEqual(set(jobs["production"]["needs"]), {"candidate", "staging"})
        for key in ("repository", "digest", "head", "baseline", "previous-sha"):
            self.assertEqual(
                jobs["production"]["with"][key], jobs["staging"]["with"][key]
            )
        self.assertEqual(jobs["production"]["with"]["target"], "production")
        self.assertEqual(jobs["publish"]["needs"], "validate")


if __name__ == "__main__":
    unittest.main(verbosity=2)
