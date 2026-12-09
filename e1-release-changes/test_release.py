"""Apply both delivery patches to clean baseline clones and run their gate suites."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
env = dict(
    os.environ, PATH=str(Path(sys.executable).parent) + os.pathsep + os.environ["PATH"]
)
targets = (
    ("abca", "681770d5095e21c805d9678d94a9b2ccdc8b8e03", "abca-release-gates.patch"),
    ("agentic-platform", "d94cc2fe58f530e47a1c51e032fa30f269690198", "platform-release-gates.patch"),
)

with tempfile.TemporaryDirectory() as directory:
    for name, revision, patch in targets:
        repo = Path(directory) / name
        subprocess.run(
            ["git", "clone", "-q", "--no-hardlinks", str(root / "repos" / name), str(repo)],
            check=True,
        )
        subprocess.run(["git", "checkout", "-q", "--detach", revision], cwd=repo, check=True)
        subprocess.run(
            ["git", "apply", "--index", str(root / "e1-release-changes" / patch)],
            cwd=repo, check=True,
        )
        subprocess.run(["git", "diff", "--cached", "--check"], cwd=repo, check=True)
        subprocess.run(
            [sys.executable, ".github/tests/test_release.py"], cwd=repo, env=env, check=True
        )
