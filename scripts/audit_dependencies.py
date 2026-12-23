"""Run pip-audit and keep the unpatched Pillow finding visible in CI."""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory


def audit(args: list[str]) -> int:
    with TemporaryDirectory() as folder:
        report = Path(folder) / "audit.json"
        result = subprocess.run(
            [sys.executable, "-m", "pip_audit", *args, "-f", "json", "-o", str(report)], check=False
        )
        if result.returncode != 1 or not report.is_file():
            return result.returncode
        dependencies = json.loads(report.read_text(encoding="utf-8"))["dependencies"]

    findings = [
        (package["name"], package["version"], issue)
        for package in dependencies
        for issue in package.get("vulns", [])
    ]
    for name, version, issue in findings:
        print(name, version, issue["id"], "fixes", issue["fix_versions"])
    if len(findings) == 1:
        name, version, issue = findings[0]
        if (
            name == "pillow"
            and version == "13.0.0"
            and issue["id"] == "CVE-2026-137940"
            and issue["fix_versions"] == []
        ):
            print("::warning::CVE-2026-137940 has no patched release. DocumentRAG does not use ImageMath division or modulo.")
            return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(audit(sys.argv[1:]))
