"""Require immutable container images in the stored Helm rollback manifest."""

import re
import sys
import yaml

docs = yaml.safe_load_all(sys.stdin)
deployments = [
    doc
    for doc in docs
    if doc
    and doc.get("kind") == "Deployment"
    and doc["metadata"]["name"] == sys.argv[1]
]
if len(deployments) != 1:
    sys.exit("Expected one matching Deployment in rollback manifest")
pod = deployments[0]["spec"]["template"]["spec"]
images = [item["image"] for item in pod["containers"] + pod.get("initContainers", [])]
if not images or not all(
    re.fullmatch(r"[^\s@]+@sha256:[0-9a-f]{64}", image) for image in images
):
    sys.exit("Rollback requires digest-pinned images")

if len(sys.argv) == 3:
    main = [c["image"] for c in pod["containers"] if c.get("name") == "agentic-service"]
    if len(main) != 1 or main[0].split("@")[-1] != sys.argv[2]:
        sys.exit("Rendered agent container differs from reviewed digest")

for image in sorted(images):
    print(image)
