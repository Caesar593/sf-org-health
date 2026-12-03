import json

import httpx

import fake_org
from sf_org_health import report


def error_response(code, message, status=400):
    return httpx.Response(status, json=[{"message": message, "errorCode": code}])


def test_html_escapes_salesforce_data():
    html = report.render_html(fake_org.scan_report())

    assert "<script>" not in html
    assert "Promo Code &lt;script&gt;alert(1)&lt;/script&gt;" in html


def test_html_shows_and_escapes_flow_interview_errors():
    def fault_with_markup(request):
        if "FROM FlowInterview " in request.url.params.get("q", ""):
            body = fake_org.load("flow_interview.json")
            body["records"][0]["Error"] = "Invalid value <none> & no recipient"
            return httpx.Response(200, json=body)

    html = report.render_html(fake_org.scan_report())
    assert "INVALID_EMAIL_ADDRESS, Email address is invalid" in html

    html = report.render_html(fake_org.scan_report(fault_with_markup))
    assert "<td>Invalid value &lt;none&gt; &amp; no recipient</td>" in html


def test_html_is_self_contained_and_has_every_section():
    html = report.render_html(fake_org.scan_report())

    assert "https://lakeside-supply.my.salesforce.com" in html
    assert "API version: 62.0" in html
    assert "2026-12-01T09:00:00Z" in html
    assert html.count("<h2>") == 6
    assert "<link" not in html and "src=" not in html


def test_json_round_trips_the_report():
    data = fake_org.scan_report()
    assert json.loads(report.render_json(data)) == data


def test_failed_section_is_shown_in_console_and_html():
    def deny_limits(request):
        if request.url.path.endswith("/limits"):
            return error_response("REQUEST_LIMIT_EXCEEDED", "TotalRequests Limit exceeded.", 403)

    data = fake_org.scan_report(deny_limits)

    summary = report.console_summary(data)
    assert summary.endswith(
        "Limits (flagged at 80% used)\n"
        "  error: REQUEST_LIMIT_EXCEEDED: TotalRequests Limit exceeded.\n"
    )
    assert "Error: REQUEST_LIMIT_EXCEEDED" in report.render_html(data)


def test_console_explains_missing_flow_interview_log():
    def no_log(request):
        if "FROM FlowInterviewLog" in request.url.params.get("q", ""):
            return error_response(
                "INVALID_TYPE", "sObject type 'FlowInterviewLog' is not supported."
            )

    summary = report.console_summary(fake_org.scan_report(no_log))
    assert "  FlowInterviewLog: not available in this org\n" in summary


def test_console_lists_object_errors_without_dropping_other_objects():
    summary = report.console_summary(fake_org.scan_report(objects=["Invoice__c", "Lead"]))
    assert "  Invoice__c: error NOT_FOUND: The requested resource does not exist\n" in summary
    assert "  Lead: 0 of 1 custom field unused\n" in summary
