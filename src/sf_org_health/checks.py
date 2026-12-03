"""One function per check. Each takes the client and options and returns plain data."""

from .client import SalesforceClient, SalesforceError

TOTAL_COUNT_QUERY = "SELECT COUNT() FROM {object}"
POPULATED_COUNT_QUERY = "SELECT COUNT() FROM {object} WHERE {field} != null"
CHECKBOX_COUNT_QUERY = "SELECT COUNT() FROM {object} WHERE {field} = true"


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
