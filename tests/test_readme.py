import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
README = REPO_ROOT / "README.md"


def _claimed_test_count() -> int:
    text = README.read_text()
    match = re.search(r"(\d+)\s+tests,\s+\d+%\s+statement coverage", text)
    assert match, "README Testing section no longer states '<N> tests, <N>% statement coverage'"
    return int(match.group(1))


def _actual_test_count() -> int:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    match = re.search(r"(\d+) tests? collected", result.stdout)
    assert match, f"could not parse collected test count from pytest output:\n{result.stdout}"
    return int(match.group(1))


def test_readme_test_count_matches_actual_suite_size():
    assert _claimed_test_count() == _actual_test_count()
