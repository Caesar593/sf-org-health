import httpx

import fake_org
from sf_org_health import checks


def by_name(rows, key="name"):
    return {row[key]: row for row in rows}


def test_field_population_reports_unused_skipped_and_errored_fields():
    result = checks.field_population(fake_org.client(), ["Account", "Opportunity"])
    account, opportunity = result["objects"]

    assert account["record_count"] == 1240
    fields = by_name(account["fields"])
    assert {n for n, f in fields.items() if f["status"] == "unused"} == {
        "Fax_Opt_Out_Date__c",
        "Legacy_ERP_Id__c",
    }
    assert fields["Account_Notes__c"]["status"] == "skipped"
    assert fields["Account_Notes__c"]["detail"] == "not filterable"
    assert fields["Region__c"]["percent"] == 95.2
    assert "Days_Since_Last_Order__c" not in fields  # formula
    assert "Name" not in fields  # standard

    ship_via = by_name(opportunity["fields"])["Ship_Via__c"]
    assert ship_via["status"] == "error"
    assert ship_via["detail"].startswith("QUERY_TIMEOUT")
    assert by_name(opportunity["fields"])["Old_Promo_Code__c"]["status"] == "unused"


def test_checkbox_counts_checked_records_and_other_types_count_non_null():
    queries = []

    def record(request):
        if "q" in request.url.params:
            queries.append(request.url.params["q"])

    checks.field_population(fake_org.client(record), ["Opportunity"])

    assert "SELECT COUNT() FROM Opportunity WHERE Expedite__c = true" in queries
    assert "SELECT COUNT() FROM Opportunity WHERE Competitor__c != null" in queries
    assert not any("Margin_Pct__c" in q for q in queries)


def test_object_with_no_records_is_not_reported_as_unused():
    (case,) = checks.field_population(fake_org.client(), ["Case"])["objects"]
    assert case == {"object": "Case", "record_count": 0, "fields": []}


def test_missing_object_records_error_and_later_objects_still_run():
    result = checks.field_population(fake_org.client(), ["Invoice__c", "Lead"])
    missing, lead = result["objects"]

    assert missing == {
        "object": "Invoice__c",
        "error": "NOT_FOUND: The requested resource does not exist",
    }
    assert lead["fields"][0]["populated"] == 640


def test_users_groups_idle_users_by_license_next_to_seats():
    result = checks.users(fake_org.client(), fake_org.NOW, idle_days=90)

    assert result["active_count"] == 11
    assert result["deactivated_count"] == 23
    assert result["licenses"] == [
        {"name": "Chatter Free", "used": 0, "total": 5000, "idle": 0},
        {"name": "Salesforce", "used": 8, "total": 10, "idle": 3},
        {"name": "Salesforce Platform", "used": 3, "total": 5, "idle": 2},
    ]
    idle = [u["username"] for u in result["idle_users"]]
    assert idle[0] == "order.sync@lakeside.example.com"  # never logged in sorts first
    assert "dana.whitfield@lakeside.example.com" in idle
    assert "ana.ruiz@lakeside.example.com" not in idle


def test_idle_days_moves_the_cutoff():
    result = checks.users(fake_org.client(), fake_org.NOW, idle_days=365)
    assert {u["last_login"] for u in result["idle_users"]} == {None}


def test_flow_errors_are_grouped_by_flow():
    result = checks.flow_errors(fake_org.client(), flow_days=30)

    assert result["error_log"] == {
        "available": True,
        "flows": [
            {
                "flow": "Order_Sync_After_Save",
                "errors": 4,
                "versions": [6, 7],
                "last_seen": "2026-11-28T14:02:11.000+0000",
            },
            {
                "flow": "Lead_Assignment_Router",
                "errors": 1,
                "versions": [3],
                "last_seen": "2026-11-14T13:01:48.000+0000",
            },
        ],
    }
    interview = result["failed_interviews"]["interviews"][0]
    assert interview["current_element"] == "Send_Reminder_Email"
    assert interview["error"].startswith("An error occurred at element Send_Reminder_Email")


def test_unavailable_flow_interview_log_does_not_fail_the_check():
    def no_log_object(request):
        if "FROM FlowInterviewLog" in request.url.params.get("q", ""):
            body = [
                {
                    "message": "sObject type 'FlowInterviewLog' is not supported.",
                    "errorCode": "INVALID_TYPE",
                }
            ]
            return httpx.Response(400, json=body)

    result = checks.flow_errors(fake_org.client(no_log_object), flow_days=30)

    assert result["error_log"] == {"available": False, "flows": []}
    assert result["failed_interviews"]["available"] is True


def test_permission_sprawl_names_the_profile_or_permission_set_that_grants_each():
    result = checks.permission_sprawl(fake_org.client())

    modify_all = by_name(result["permissions"], "permission")["ModifyAllData"]
    assert modify_all == {
        "permission": "ModifyAllData",
        "user_count": 3,
        "sources": ["Permission set: Data Steward", "Profile: System Administrator"],
    }
    author_apex = by_name(result["permissions"], "permission")["AuthorApex"]
    assert "Permission set group: Release Managers" in author_apex["sources"]

    users = by_name(result["users"], "username")
    assert len(users) == 6  # both pages of PermissionSetAssignment
    assert users["tom.hale@lakeside.example.com"]["permissions"] == ["ViewAllData"]
    assert users["ana.ruiz@lakeside.example.com"]["permissions"] == list(
        checks.HIGH_RISK_PERMISSIONS
    )


def test_validation_rules_counted_per_object():
    result = checks.validation_rules(fake_org.client())
    assert result["objects"] == [
        {"object": "Account", "active": 3, "inactive": 1},
        {"object": "Lead", "active": 2, "inactive": 0},
        {"object": "Opportunity", "active": 5, "inactive": 2},
        {"object": "Shipment__c", "active": 1, "inactive": 0},
    ]


def test_limits_compute_usage_flag_at_80_percent_and_skip_zero_max():
    limits = by_name(checks.org_limits(fake_org.client())["limits"])

    assert limits["DailyApiRequests"] == {
        "name": "DailyApiRequests",
        "used": 2616,
        "max": 115000,
        "percent": 2.3,
        "flagged": False,
    }
    assert limits["DataStorageMB"]["flagged"] is True
    assert limits["DataStorageMB"]["percent"] == 84.0
    assert "ActiveScratchOrgs" not in limits


def test_limit_exactly_at_80_percent_is_flagged():
    def at_threshold(request):
        if request.url.path.endswith("/limits"):
            return httpx.Response(200, json={"DailyApiRequests": {"Max": 1000, "Remaining": 200}})

    (row,) = checks.org_limits(fake_org.client(at_threshold))["limits"]
    assert row["flagged"] is True


def test_scan_records_a_failing_check_and_runs_the_rest():
    def deny_tooling(request):
        if request.url.path.endswith("/tooling/query"):
            body = [{"message": "Insufficient Privileges", "errorCode": "INSUFFICIENT_ACCESS"}]
            return httpx.Response(403, json=body)

    report = checks.scan(
        fake_org.client(deny_tooling),
        fake_org.CONFIG,
        objects=["Lead"],
        idle_days=90,
        flow_days=30,
        now=fake_org.NOW,
    )

    assert report["sections"]["validation_rules"] == {
        "error": "INSUFFICIENT_ACCESS: Insufficient Privileges"
    }
    assert checks.failed_sections(report) == ["validation_rules"]
    assert report["sections"]["limits"]["limits"]
    assert report["scanned_at"] == "2026-12-01T09:00:00Z"
