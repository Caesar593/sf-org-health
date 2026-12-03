"""One function per check. Each takes the client and options and returns plain data."""

from datetime import datetime, timedelta

from .client import SalesforceClient, SalesforceError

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
        "idle_days": idle_days,
        "active_count": len(active),
        "deactivated_count": client.count(DEACTIVATED_USERS_QUERY),
        "licenses": sorted(licenses.values(), key=lambda r: r["name"]),
        "idle_users": idle,
    }


def _is_idle(last_login: str | None, cutoff: datetime) -> bool:
    return last_login is None or parse_datetime(last_login) < cutoff


def _user_row(record: dict) -> dict:
    return {
        "username": record["Username"],
        "name": record["Name"],
        "profile": record["Profile"]["Name"],
        "license": record["Profile"]["UserLicense"]["Name"],
        "last_login": record["LastLoginDate"],
    }


def parse_datetime(value: str) -> datetime:
    """Parse a Salesforce datetime such as 2026-11-30T16:41:12.000+0000."""
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%f%z")
