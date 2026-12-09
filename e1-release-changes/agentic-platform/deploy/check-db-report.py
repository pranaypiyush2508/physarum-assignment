"""Fail the release when required live Postgres probes disappear or skip."""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

required = {
    "test_owner_can_read_and_update_own_session",
    "test_attacker_cannot_read_victim_memories",
}
cases = ET.parse(Path(sys.argv[1])).findall(".//testcase")
if not required.issubset({case.get("name") for case in cases}):
    sys.exit("Missing session or memory probe")
if any(
    case.find(tag) is not None
    for case in cases
    for tag in ("failure", "error", "skipped")
):
    sys.exit("Postgres probes failed or skipped")
