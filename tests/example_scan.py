"""Scan the fake Lakeside Supply Co org in tests/fixtures and print the console summary.

The README example is this script's output; test_readme.py keeps the two in sync.
"""

import fake_org
from sf_org_health.report import console_summary

if __name__ == "__main__":
    print(console_summary(fake_org.scan_report()), end="")
