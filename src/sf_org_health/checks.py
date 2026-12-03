"""One function per check. Each takes the client and options and returns plain data."""

from datetime import datetime, timedelta

from .client import SalesforceClient, SalesforceError
from .config import Config

TOTAL_COUNT_QUERY = "SELECT COUNT() FROM {object}"
POPULATED_COUNT_QUERY = "SELECT COUNT() FROM {object} WHERE {field} != null"
CHECKBOX_COUNT_QUERY = "SELECT COUNT() FROM {object} WHERE {field} = true"

ACTIVE_USERS_QUERY = (
    "SELECT Id, Username, Name, LastLoginDate, Profile.Name, Profile.UserLicense.Name "
    "FROM User WHERE IsActive = true AND UserType = 'Standard'"
)
DEACTIVATED_USERS_QUERY = (
    "SELECT COUNT() FROM User WHERE IsActive = false AND UserType = 'Standard'"
)
LICENSES_QUERY = "SELECT Name, TotalLicenses, UsedLicenses FROM UserLicense WHERE TotalLicenses > 0"

FLOW_ERROR_LOG_QUERY = (
    "SELECT FlowDeveloperName, FlowVersionNumber, InterviewStartTimestamp FROM FlowInterviewLog "
    "WHERE InterviewStatus = 'Error' AND InterviewStartTimestamp = LAST_N_DAYS:{days}"
)
FAILED_INTERVIEWS_QUERY = (
    "SELECT Id, InterviewLabel, CurrentElement, InterviewStatus, Error, CreatedDate "
    "FROM FlowInterview WHERE InterviewStatus = 'Error'"
)

HIGH_RISK_PERMISSIONS = (
    "ModifyAllData",
    "ViewAllData",
    "AuthorApex",
    "ManageUsers",
    "CustomizeApplication",
    "ManageProfilesPermissionsets",
)
# Every profile is backed by a permission set (IsOwnedByProfile = true) and every user has a
# PermissionSetAssignment row for it, so this one query covers profiles, permission sets and
# permission set groups.
PERMISSION_ASSIGNMENTS_QUERY = (
    "SELECT Assignee.Username, Assignee.Name, PermissionSet.Name, PermissionSet.Label, "
    "PermissionSet.IsOwnedByProfile, PermissionSet.Profile.Name, PermissionSet.Type, "
    + ", ".join(f"PermissionSet.Permissions{p}" for p in HIGH_RISK_PERMISSIONS)
    + " FROM PermissionSetAssignment WHERE Assignee.IsActive = true AND ("
    + " OR ".join(f"PermissionSet.Permissions{p} = true" for p in HIGH_RISK_PERMISSIONS)
    + ")"
)

VALIDATION_RULES_QUERY = "SELECT EntityDefinition.QualifiedApiName, Active FROM ValidationRule"

LIMIT_WARNING_PERCENT = 80


def field_population(client: SalesforceClient, objects: list[str]) -> dict:
    return {"objects": [_object_population(client, name) for name in objects]}


def _object_population(client: SalesforceClient, sobject: str) -> dict:
    try:
        describe = client.get(f"/sobjects/{sobject}/describe")
        total = client.count(TOTAL_COUNT_QUERY.format(object=sobject))
    except SalesforceError as exc:
        return {"object": sobject, "error": str(exc)}

    # Formula and roll-up summary values are computed on read, so a fill rate means nothing.
    fields = [f for f in describe["fields"] if f["custom"] and not f["calculated"]]
    result = {"object": sobject, "record_count": total, "fields": []}
    if total == 0:
        return result
    for field in sorted(fields, key=lambda f: f["name"]):
        result["fields"].append(_field_population(client, sobject, field, total))
    return result


def _field_population(client: SalesforceClient, sobject: str, field: dict, total: int) -> dict:
    row = {
        "name": field["name"],
        "label": field["label"],
        "type": field["type"],
        "populated": None,
        "percent": None,
        "status": "skipped",
        "detail": "",
    }
    if not field["filterable"]:
        # Long text, rich text and encrypted fields can't appear in a WHERE clause.
        row["detail"] = "not filterable"
        return row

    # A checkbox is never null, so "populated" means checked.
    template = CHECKBOX_COUNT_QUERY if field["type"] == "boolean" else POPULATED_COUNT_QUERY
    try:
        populated = client.count(template.format(object=sobject, field=field["name"]))
    except SalesforceError as exc:
        # Usually QUERY_TIMEOUT on a big object; one slow field shouldn't sink the object.
        row["status"] = "error"
        row["detail"] = str(exc)
        return row

    row["populated"] = populated
    row["percent"] = round(100 * populated / total, 1)
    row["status"] = "unused" if populated == 0 else "populated"
    return row


def users(client: SalesforceClient, now: datetime, idle_days: int) -> dict:
    cutoff = now - timedelta(days=idle_days)
    active = client.query(ACTIVE_USERS_QUERY)
    idle = [_user_row(u) for u in active if _is_idle(u["LastLoginDate"], cutoff)]
    idle.sort(key=lambda u: (u["license"], u["last_login"] or ""))

    licenses = {}
    for rec in client.query(LICENSES_QUERY):
        licenses[rec["Name"]] = {
            "name": rec["Name"],
            "used": rec["UsedLicenses"],
            "total": rec["TotalLicenses"],
            "idle": 0,
        }
    for user in idle:
        # Count the user even if their license is missing from the UserLicense rows.
        unknown = {"name": user["license"], "used": None, "total": None, "idle": 0}
        licenses.setdefault(user["license"], unknown)["idle"] += 1

    return {
        "active_count": len(active),
        "deactivated_count": client.count(DEACTIVATED_USERS_QUERY),
        "licenses": sorted(licenses.values(), key=lambda r: r["name"]),
        "idle_users": idle,
    }


def _is_idle(last_login: str | None, cutoff: datetime) -> bool:
    return last_login is None or _parse_datetime(last_login) < cutoff


def _user_row(record: dict) -> dict:
    return {
        "username": record["Username"],
        "name": record["Name"],
        "profile": record["Profile"]["Name"],
        "license": record["Profile"]["UserLicense"]["Name"],
        "last_login": record["LastLoginDate"],
    }


def _parse_datetime(value: str) -> datetime:
    """Parse a Salesforce datetime such as 2026-11-30T16:41:12.000+0000."""
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z")


def flow_errors(client: SalesforceClient, flow_days: int) -> dict:
    log = _query_if_available(client, FLOW_ERROR_LOG_QUERY.format(days=flow_days))
    interviews = _query_if_available(client, FAILED_INTERVIEWS_QUERY)
    return {
        "error_log": {
            "available": log is not None,
            "flows": _group_flow_errors(log or []),
        },
        "failed_interviews": {
            "available": interviews is not None,
            "interviews": [
                {
                    "id": rec["Id"],
                    "label": rec["InterviewLabel"],
                    "current_element": rec["CurrentElement"],
                    "error": rec["Error"],
                    "created": rec["CreatedDate"],
                }
                for rec in interviews or []
            ],
        },
    }


def _query_if_available(client: SalesforceClient, soql: str) -> list[dict] | None:
    """Return None when the object isn't exposed in this org instead of failing the check."""
    try:
        return client.query(soql)
    except SalesforceError as exc:
        if exc.error_code == "INVALID_TYPE":
            return None
        raise


def _group_flow_errors(records: list[dict]) -> list[dict]:
    flows = {}
    for rec in records:
        name = rec["FlowDeveloperName"]
        row = flows.setdefault(name, {"flow": name, "errors": 0, "versions": [], "last_seen": ""})
        row["errors"] += 1
        if rec["FlowVersionNumber"] not in row["versions"]:
            row["versions"].append(rec["FlowVersionNumber"])
        # Same fixed format and +0000 offset on every row, so string order is time order.
        row["last_seen"] = max(row["last_seen"], rec["InterviewStartTimestamp"] or "")
    for row in flows.values():
        row["versions"].sort()
    return sorted(flows.values(), key=lambda r: (-r["errors"], r["flow"]))


def permission_sprawl(client: SalesforceClient) -> dict:
    holders = {p: set() for p in HIGH_RISK_PERMISSIONS}
    granted_by = {p: set() for p in HIGH_RISK_PERMISSIONS}
    users = {}
    for rec in client.query(PERMISSION_ASSIGNMENTS_QUERY):
        username, pset = rec["Assignee"]["Username"], rec["PermissionSet"]
        source = _permission_source(pset)
        user = users.setdefault(
            username, {"name": rec["Assignee"]["Name"], "permissions": set(), "sources": set()}
        )
        user["sources"].add(source)
        for perm in HIGH_RISK_PERMISSIONS:
            if pset[f"Permissions{perm}"]:
                holders[perm].add(username)
                granted_by[perm].add(source)
                user["permissions"].add(perm)

    return {
        "permissions": [
            {"permission": p, "user_count": len(holders[p]), "sources": sorted(granted_by[p])}
            for p in HIGH_RISK_PERMISSIONS
        ],
        "users": [
            {
                "username": username,
                "name": user["name"],
                "permissions": [p for p in HIGH_RISK_PERMISSIONS if p in user["permissions"]],
                "sources": sorted(user["sources"]),
            }
            for username, user in sorted(users.items())
        ],
    }


def _permission_source(pset: dict) -> str:
    if pset["IsOwnedByProfile"]:
        return f"Profile: {pset['Profile']['Name']}"
    if pset["Type"] == "Group":
        return f"Permission set group: {pset['Label']}"
    return f"Permission set: {pset['Label']}"


def validation_rules(client: SalesforceClient) -> dict:
    counts = {}
    for rec in client.tooling_query(VALIDATION_RULES_QUERY):
        name = rec["EntityDefinition"]["QualifiedApiName"]
        row = counts.setdefault(name, {"object": name, "active": 0, "inactive": 0})
        row["active" if rec["Active"] else "inactive"] += 1
    return {"objects": [counts[name] for name in sorted(counts)]}


def org_limits(client: SalesforceClient) -> dict:
    rows = []
    for name, entry in sorted(client.get("/limits").items()):
        # Max is 0 for features the org doesn't have (scratch orgs on a non-Dev Hub, etc.).
        if entry["Max"] <= 0:
            continue
        used = entry["Max"] - entry["Remaining"]
        rows.append(
            {
                "name": name,
                "used": used,
                "max": entry["Max"],
                "percent": round(100 * used / entry["Max"], 1),
                "flagged": 100 * used >= LIMIT_WARNING_PERCENT * entry["Max"],
            }
        )
    return {"limits": rows}


def scan(
    client: SalesforceClient,
    config: Config,
    *,
    objects: list[str],
    idle_days: int,
    flow_days: int,
    now: datetime,
) -> dict:
    checks = {
        "fields": lambda: field_population(client, objects),
        "users": lambda: users(client, now, idle_days),
        "flows": lambda: flow_errors(client, flow_days),
        "permissions": lambda: permission_sprawl(client),
        "validation_rules": lambda: validation_rules(client),
        "limits": lambda: org_limits(client),
    }
    sections = {}
    for name, check in checks.items():
        try:
            sections[name] = check()
        except SalesforceError as exc:
            sections[name] = {"error": str(exc)}
    return {
        "instance_url": config.instance_url,
        "api_version": config.api_version,
        "scanned_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "options": {"objects": objects, "idle_days": idle_days, "flow_days": flow_days},
        "sections": sections,
    }


def failed_sections(report: dict) -> list[str]:
    return [name for name, section in report["sections"].items() if "error" in section]
