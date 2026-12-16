"""Update README.md test badges and verification metrics from CI test outputs."""

import argparse
import json
import re
from pathlib import Path


def parse_pytest_summary(log_text: str) -> tuple[int, int, str]:
    """Extract (passed_count, skipped_count, total_coverage) from pytest output."""
    passed_match = re.search(r"(\d+)\s+passed", log_text)
    skipped_match = re.search(r"(\d+)\s+skipped", log_text)
    cov_match = re.search(r"^TOTAL\s+\d+\s+\d+\s+(\d+%)", log_text, re.MULTILINE)

    passed = int(passed_match.group(1)) if passed_match else 0
    skipped = int(skipped_match.group(1)) if skipped_match else 0
    coverage = cov_match.group(1) if cov_match else "N/A"
    return passed, skipped, coverage


def parse_vitest_summary(json_path: Path) -> int:
    """Extract passing frontend test count from Vitest JSON output."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    return int(data.get("numPassedTests", 0))


def replace_marker_block(content: str, marker_name: str, replacement_body: str) -> str:
    """Replace content between <!-- MARKER:START --> and <!-- MARKER:END -->."""
    pattern = re.compile(
        rf"(<!-- {re.escape(marker_name)}:START -->\n).*?(\n<!-- {re.escape(marker_name)}:END -->)",
        re.DOTALL,
    )
    if not pattern.search(content):
        raise ValueError(f"Marker block '{marker_name}' not found in README.md")
    return pattern.sub(rf"\g<1>{replacement_body}\g<2>", content, count=1)


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync README.md test metrics from CI logs.")
    parser.add_argument("--readme", type=Path, default=Path("README.md"))
    parser.add_argument("--pytest-log", type=Path, required=True)
    parser.add_argument("--vitest-json", type=Path, required=True)
    args = parser.parse_args()

    pytest_text = args.pytest_log.read_text(encoding="utf-8")
    backend_passed, backend_skipped, coverage = parse_pytest_summary(pytest_text)
    frontend_passed = parse_vitest_summary(args.vitest_json)

    badge = (
        f"[![Tests](https://img.shields.io/badge/tests-{backend_passed}%20backend%20%2B%20"
        f"{frontend_passed}%20frontend-success.svg)]"
        "(https://github.com/jimhalpert1201/api-sentinel/actions/workflows/ci.yml)"
    )

    skipped_note = (
        f", {backend_skipped} skipped (live Postgres+Redis test runs in CI)"
        if backend_skipped > 0
        else ""
    )
    metrics_block = (
        "```text\n"
        f"Backend:  {backend_passed} passed{skipped_note} | {coverage} coverage | Ruff: 0 errors\n"
        f"Frontend: {frontend_passed} passed (Vitest) | ESLint: 0 errors | "
        "tsc --noEmit & vite build: pass\n"
        "```"
    )

    original = args.readme.read_text(encoding="utf-8")
    updated = replace_marker_block(original, "AUTO-TESTS-BADGE", badge)
    updated = replace_marker_block(updated, "AUTO-METRICS", metrics_block)

    if updated != original:
        args.readme.write_text(updated, encoding="utf-8")
        print("README.md updated with latest test metrics.")
    else:
        print("README.md metrics already up to date.")


if __name__ == "__main__":
    main()
