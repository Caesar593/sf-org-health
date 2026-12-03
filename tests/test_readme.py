import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_readme_example_matches_example_scan_output():
    readme = (ROOT / "README.md").read_text()
    example = re.search(r"<!-- example-output -->\n```text\n(.*?)```", readme, re.DOTALL)
    assert example, "README is missing the example-output block"

    result = subprocess.run(
        [sys.executable, str(ROOT / "tests" / "example_scan.py")],
        capture_output=True,
        text=True,
        check=True,
    )
    assert example.group(1) == result.stdout
