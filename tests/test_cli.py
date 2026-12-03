import json

import httpx
import pytest

import fake_org
from sf_org_health.cli import run

ENV = {
    "SF_INSTANCE_URL": "https://lakeside-supply.my.salesforce.com",
    "SF_ACCESS_TOKEN": "placeholder-token",
}


def scan(tmp_path, *extra, override=None):
    argv = ["scan", "--out-dir", str(tmp_path), *extra]
    return run(argv, ENV, transport=fake_org.transport(override), now=fake_org.NOW)


def test_scan_writes_both_reports_and_exits_zero(tmp_path, capsys):
    methods = []

    def record(request):
        methods.append(request.method)

    assert scan(tmp_path, override=record) == 0

    data = json.loads((tmp_path / "report.json").read_text())
    assert data["options"] == {
        "objects": ["Account", "Contact", "Opportunity", "Case", "Lead"],
        "idle_days": 90,
        "flow_days": 30,
    }
    assert "<h1>sf-org-health report</h1>" in (tmp_path / "report.html").read_text()
    assert set(methods) == {"GET"}

    out = capsys.readouterr().out
    assert "DataStorageMB: 4,301 of 5,120 (84.0%) FLAGGED" in out
    assert "placeholder-token" not in out
    assert "placeholder-token" not in (tmp_path / "report.json").read_text()


def test_options_are_passed_through(tmp_path):
    scan(tmp_path, "--objects", "Lead", "--idle-days", "365", "--flow-days", "7")

    data = json.loads((tmp_path / "report.json").read_text())
    assert [o["object"] for o in data["sections"]["fields"]["objects"]] == ["Lead"]
    assert len(data["sections"]["users"]["idle_users"]) == 2
    assert data["options"]["flow_days"] == 7


def test_check_error_exits_one_but_still_writes_reports(tmp_path, capsys):
    def deny_users(request):
        if "FROM User " in request.url.params.get("q", ""):
            body = [{"message": "Insufficient Privileges", "errorCode": "INSUFFICIENT_ACCESS"}]
            return httpx.Response(403, json=body)

    assert scan(tmp_path, override=deny_users) == 1
    assert (tmp_path / "report.html").exists()
    assert "Checks with errors: users" in capsys.readouterr().err


def test_missing_config_exits_two_without_calling_salesforce(tmp_path, capsys):
    def fail(request):
        raise AssertionError("should not call Salesforce")

    code = run(["scan", "--out-dir", str(tmp_path)], {}, transport=httpx.MockTransport(fail))

    assert code == 2
    assert "SF_INSTANCE_URL is not set" in capsys.readouterr().err
    assert not (tmp_path / "report.json").exists()


@pytest.mark.parametrize(
    "args",
    [["--objects", "Account;DELETE"], ["--idle-days", "0"], ["--flow-days", "-5"]],
)
def test_bad_arguments_exit_two(tmp_path, args):
    with pytest.raises(SystemExit) as info:
        scan(tmp_path, *args)
    assert info.value.code == 2
