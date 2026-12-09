"""Local gate tests. AWS, Helm and HTTP responses are synthetic and all writes are logged."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import yaml

ROOT = Path(__file__).resolve().parents[2]
ACCOUNT = "123456789012"
PREFIX = f"arn:aws:cloudformation:us-east-1:{ACCOUNT}:"
STACK = PREFIX + "stack/agent/fixture"
PLAN = PREFIX + "changeSet/release/fixture"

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
if name == "aws":
    if args[0] == "sts":
        print("000000000000" if case == "wrong-account" else os.environ["EXPECTED_ACCOUNT"])
    elif args[1] == "describe-change-set":
        data = dict(Status="CREATE_COMPLETE", ExecutionStatus="AVAILABLE",
                    StackId=os.environ["APPROVED_STACK_ID"], ChangeSetId=os.environ["APPROVED_CHANGE_SET_ARN"])
        for scenario, key in [("stale", "ExecutionStatus"), ("wrong-stack", "StackId"), ("wrong-plan", "ChangeSetId")]:
            if case == scenario: data[key] = "different"
        print(json.dumps(data))
    elif args[1] == "wait" and case == "stack-failure":
        sys.exit(1)
"""


class ReleaseGates(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.log = self.tmp / "calls"
        self.log.touch()
        for name in ("aws", "curl"):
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
            APPROVED_STACK_ID=STACK,
            APPROVED_CHANGE_SET_ARN=PLAN,
            EXPECTED_ACCOUNT=ACCOUNT,
            AWS_REGION="us-east-1",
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

    def test_abca_queue_requires_all_three_checks(self):
        config = yaml.safe_load((ROOT / ".mergify.yml").read_text())
        expected = {
            "status-success=build (agentcore)",
            "status-success=Secrets, deps, and workflow scan",
            "status-success=Emulator integration tests",
        }
        for conditions in (
            config["queue_rules"][0]["queue_conditions"],
            config["pull_request_rules"][-1]["conditions"],
        ):
            self.assertTrue(
                expected.issubset(c for c in conditions if isinstance(c, str))
            )
            teams = next(c["or"] for c in conditions if isinstance(c, dict))
            self.assertIn("approved-reviews-by=@coding-agents-maintainers", teams)
            self.assertIn("#approved-reviews-by>=1", conditions)
        self.assertFalse((ROOT / ".github/workflows/auto-approve.yml").exists())
        self.assertNotIn(
            "labels: auto-approve",
            (ROOT / ".github/workflows/upgrade-main.yml").read_text(),
        )

    def test_abca_execution_boundary(self):
        for case in (
            "healthy",
            "wrong-account",
            "wrong-stack",
            "wrong-plan",
            "stale",
            "stack-failure",
        ):
            with self.subTest(case=case):
                code, calls = self.invoke(
                    "scripts/execute-reviewed-update.sh", [], case
                )
                self.assertEqual(code == 0, case == "healthy")
                self.assertEqual(
                    "aws cloudformation execute-change-set --change-set-name " + PLAN
                    in calls,
                    case in ("healthy", "stack-failure"),
                )
                self.assertEqual(
                    "wait stack-update-complete" in calls,
                    case in ("healthy", "stack-failure"),
                )

    def test_abca_staging_smoke(self):
        # Use the production smoke entry point with synthetic AWS/API replies.
        mock = self.tmp / "aws"
        mock.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
if args[0] == "cloudformation":
    print(json.dumps([dict(OutputKey=k, OutputValue=v) for k,v in
        [("ApiUrl","https://fixture.invalid"),("TaskTableName","tasks"),("UserConcurrencyTableName","seats")]]))
elif "tasks" in args:
    print("smoke-user")
else:
    used = os.environ["CASE"] == "leaked-seat" and Path(os.environ["HAD_TASK"]).exists()
    print(json.dumps({"Item":{"active_count":{"N":"1" if used else "0"}}}))
""")
        curl = self.tmp / "curl"
        curl.write_text("""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
Path(os.environ["HAD_TASK"]).touch()
print(json.dumps({"data":{"task_id":"fixture","status":"COMPLETED",
    "compute_type":"ecs" if os.environ["CASE"] != "wrong-backend" else "agentcore",
    "agent_heartbeat_at":"now"}}))
""")
        sleep = self.tmp / "sleep"
        # Bound the synthetic deadline without waiting for a real 10-minute timeout.
        sleep.write_text("#!/bin/sh\nexit 0\n")
        sleep.chmod(0o755)
        for case in ("healthy", "wrong-backend", "leaked-seat"):
            with self.subTest(case=case):
                code, _ = self.invoke(
                    "scripts/release-compute-smoke.sh",
                    [],
                    case,
                    STACK="fixture",
                    SMOKE_AUTH_TOKEN="synthetic",
                    SMOKE_USER_ID="smoke-user",
                    SMOKE_BACKEND="ecs",
                    SMOKE_ATTEMPTS="2",
                    HAD_TASK=str(self.tmp / case),
                    GITHUB_RUN_ID="1",
                    GITHUB_RUN_ATTEMPT="1",
                    GITHUB_STEP_SUMMARY=str(self.tmp / "summary"),
                )
                self.assertEqual(code == 0, case == "healthy")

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

    def test_stateful_plan_requires_matching_successful_restore(self):
        source = f"arn:aws:dynamodb:us-east-1:{ACCOUNT}:table/tasks"
        plan = self.tmp / "plan.json"
        fake = self.tmp / "aws"
        fake.write_text('#!/bin/sh\ncat "$RESTORE_FIXTURE"\n')
        for case in (
            "in-place",
            "missing",
            "wrong source",
            "failed validation",
            "verified",
        ):
            with self.subTest(case=case):
                resource = {
                    "ResourceType": "AWS::DynamoDB::Table",
                    "PhysicalResourceId": "tasks",
                    "Action": "Modify",
                    "Replacement": "False" if case == "in-place" else "Conditional",
                }
                plan.write_text(json.dumps({"Changes": [{"ResourceChange": resource}]}))
                fixture = self.tmp / "restore.json"
                fixture.write_text(
                    json.dumps(
                        {
                            "SourceResourceArn": source
                            if case != "wrong source"
                            else "other",
                            "AccountId": ACCOUNT,
                            "Status": "COMPLETED",
                            "ValidationStatus": "FAILED"
                            if case == "failed validation"
                            else "SUCCESSFUL",
                        }
                    )
                )
                env = dict(
                    os.environ,
                    PATH=str(self.tmp) + ":" + os.environ["PATH"],
                    RESTORE_FIXTURE=str(fixture),
                    EXPECTED_ACCOUNT=ACCOUNT,
                    AWS_REGION="us-east-1",
                    RESTORE_JOBS=json.dumps(
                        {source: "job"} if case != "missing" else {}
                    ),
                )
                result = subprocess.run(
                    ["python3", "scripts/check-stateful-plan.py", str(plan)],
                    cwd=ROOT,
                    env=env,
                    capture_output=True,
                )
                self.assertEqual(
                    result.returncode == 0, case in ("in-place", "verified")
                )

    def test_production_requires_staging_and_exact_candidate(self):
        jobs = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text())[
            "jobs"
        ]
        self.assertEqual(
            set(jobs["staging"]["needs"]), {"build", "emulator", "security"}
        )
        self.assertEqual(jobs["plan"]["needs"], "staging")
        self.assertEqual(jobs["production"]["needs"], "plan")
        self.assertEqual(jobs["production"]["environment"], "production")
        execute = next(
            step
            for step in jobs["production"]["steps"]
            if "scripts/execute-reviewed-update.sh" in step.get("run", "")
        )
        self.assertEqual(
            execute["env"]["APPROVED_CHANGE_SET_ARN"], "${{ needs.plan.outputs.arn }}"
        )


if __name__ == "__main__":
    unittest.main(verbosity=2)
