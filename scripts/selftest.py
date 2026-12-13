"""One-command repository self-test verifying AST gates, releases, AC checks, and pytest."""

import subprocess
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from rb.services.query_service import list_runs, verify_run_ac  # noqa: E402
from scripts.arch_check import check_repo  # noqa: E402


def _check_docs_and_latest_run(root: Path) -> list[str]:
    issues: list[str] = []
    for rel in (
        "README.md",
        "docs/report.md",
        "docs/decisions.md",
        "docs/AGENT_GUIDE.md",
        "skills/retrieval-bench/SKILL.md",
        "docs/releases/v0.1.md",
        "docs/releases/v0.5.md",
        "docs/releases/v1.0.md",
    ):
        if not (root / rel).is_file():
            issues.append(f"Missing required deliverable: {rel}")

    runs = list_runs(root)
    completed = [r for r in runs if r.get("status") == "completed"]
    if not completed:
        issues.append("No completed run snapshot found under out/runs/")
    else:
        ac = verify_run_ac(root, str(completed[0]["run_id"]))
        if not ac["valid"]:
            issues.extend(ac["issues"])
    return issues


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    violations = check_repo(root)
    if violations:
        for v in violations:
            sys.stderr.write(f"[ARCH_ERROR] {v}\n")
        return 1
    sys.stdout.write("[SELFTEST] 1/3 AST architecture gates passed.\n")

    doc_issues = _check_docs_and_latest_run(root)
    if doc_issues:
        for item in doc_issues:
            sys.stderr.write(f"[DOD_ERROR] {item}\n")
        return 1
    sys.stdout.write("[SELFTEST] 2/3 Deliverables and snapshot AC verified.\n")

    proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=str(root))
    if proc.returncode != 0:
        return proc.returncode
    sys.stdout.write("[SELFTEST] 3/3 pytest suite passed.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
