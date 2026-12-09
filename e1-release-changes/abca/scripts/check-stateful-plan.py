"""Require a validated restore drill for affected ABCA tables and buckets."""

import json
import os
from pathlib import Path
import subprocess
import sys

plan = json.loads(Path(sys.argv[1]).read_text())
drills = json.loads(os.environ.get("RESTORE_JOBS") or "{}")
account = os.environ["EXPECTED_ACCOUNT"]
region = os.environ["AWS_REGION"]
for change in plan["Changes"]:
    resource = change["ResourceChange"]
    kind = resource["ResourceType"]
    if kind not in {"AWS::DynamoDB::Table", "AWS::S3::Bucket"}:
        continue
    if resource["Action"] != "Remove" and resource.get("Replacement") not in {
        "True",
        "Conditional",
    }:
        continue
    name = resource["PhysicalResourceId"]
    source = (
        f"arn:aws:s3:::{name}"
        if kind == "AWS::S3::Bucket"
        else f"arn:aws:dynamodb:{region}:{account}:table/{name}"
    )
    job = drills.get(source)
    if not job:
        sys.exit(f"Missing restore drill for {source}")
    report = json.loads(
        subprocess.check_output(
            [
                "aws",
                "backup",
                "describe-restore-job",
                "--restore-job-id",
                job,
                "--output",
                "json",
            ]
        )
    )
    if (
        report.get("SourceResourceArn") != source
        or report.get("AccountId") != account
        or report.get("Status") != "COMPLETED"
        or report.get("ValidationStatus") != "SUCCESSFUL"
    ):
        sys.exit(f"Restore drill {job} does not verify {source}")
    print(f"Validated restore drill {job} for {source}")
