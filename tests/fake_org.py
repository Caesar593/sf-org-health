"""Offline stand-in for the fake "Lakeside Supply Co" org, served from tests/fixtures."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx

from sf_org_health import checks
from sf_org_health.client import SalesforceClient
from sf_org_health.config import Config

FIXTURES = Path(__file__).parent / "fixtures"
CONFIG = Config("https://lakeside-supply.my.salesforce.com", "placeholder-token", "62.0")
NOW = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)
OBJECTS = ["Account", "Contact", "Opportunity", "Case", "Lead"]

QUERY_FIXTURES = {
    "User": "users.json",
    "UserLicense": "user_licenses.json",
    "FlowInterviewLog": "flow_interview_log.json",
    "FlowInterview": "flow_interview.json",
    "PermissionSetAssignment": "permission_set_assignments.json",
    "ValidationRule": "validation_rules.json",
}
# Real orgs page at 2000 rows; the fixture splits a short result to exercise nextRecordsUrl.
NEXT_PAGE_FIXTURES = {"01g5g00000AbCdEAAV-3": "permission_set_assignments_2.json"}


def load(name):
    return json.loads((FIXTURES / name).read_text())


def handle(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if request.method != "GET":
        raise AssertionError(f"unexpected {request.method} {path}")

    if path == "/services/data/v62.0/limits":
        return httpx.Response(200, json=load("limits.json"))

    describe = re.fullmatch(r"/services/data/v62\.0/sobjects/(\w+)/describe", path)
    if describe:
        fixture = FIXTURES / f"describe_{describe.group(1)}.json"
        if not fixture.exists():
            body = [{"errorCode": "NOT_FOUND", "message": "The requested resource does not exist"}]
            return httpx.Response(404, json=body)
        return httpx.Response(200, json=load(fixture.name))

    if path.endswith(("/query", "/tooling/query")):
        soql = request.url.params["q"]
        if soql.startswith("SELECT COUNT()"):
            return _count_response(soql)
        sobject = re.search(r"\bFROM (\w+)", soql).group(1)
        return httpx.Response(200, json=load(QUERY_FIXTURES[sobject]))

    locator = path.rsplit("/", 1)[-1]
    if locator in NEXT_PAGE_FIXTURES:
        return httpx.Response(200, json=load(NEXT_PAGE_FIXTURES[locator]))

    raise AssertionError(f"no fixture for GET {request.url}")


def _count_response(soql):
    value = load("counts.json")[soql]
    if isinstance(value, dict):
        return httpx.Response(value["status"], json=value["body"])
    return httpx.Response(200, json={"totalSize": value, "done": True, "records": []})


def transport(override=None) -> httpx.MockTransport:
    """override(request) may return a Response to replace the fixture, or None to fall through."""

    def handler(request):
        if override:
            response = override(request)
            if response is not None:
                return response
        return handle(request)

    return httpx.MockTransport(handler)


def client(override=None) -> SalesforceClient:
    return SalesforceClient(CONFIG, transport(override))


def scan_report(override=None, objects=OBJECTS) -> dict:
    with client(override) as sf:
        return checks.scan(sf, CONFIG, objects=objects, idle_days=90, flow_days=30, now=NOW)
