"""Render a scan report as console text, a self-contained HTML page, or JSON."""

import json
from html import escape

from .checks import LIMIT_WARNING_PERCENT

FIELD_NAMES_SHOWN = 3
FLOWS_SHOWN = 5


def render_json(report: dict) -> str:
    return json.dumps(report, indent=2) + "\n"


# Console


def console_summary(report: dict) -> str:
    sections, options = report["sections"], report["options"]
    lines = [
        f"sf-org-health: {report['instance_url']}",
        f"API v{report['api_version']}, scanned {report['scanned_at']}",
    ]
    parts = [
        ("Unused custom fields", sections["fields"], _console_fields),
        (
            f"Users (idle = active, no login in {options['idle_days']} days)",
            sections["users"],
            _console_users,
        ),
        (f"Flow errors (last {options['flow_days']} days)", sections["flows"], _console_flows),
        ("High-risk permissions (active users)", sections["permissions"], _console_permissions),
        ("Validation rules", sections["validation_rules"], _console_validation_rules),
        (
            f"Limits (flagged at {LIMIT_WARNING_PERCENT}% used)",
            sections["limits"],
            _console_limits,
        ),
    ]
    for title, section, render in parts:
        lines += ["", title]
        body = [f"error: {section['error']}"] if "error" in section else render(section)
        lines += [f"  {line}" for line in body]
    return "\n".join(lines) + "\n"


def _plural(count, word):
    return f"{count:,} {word}" + ("" if count == 1 else "s")


def _console_fields(section):
    lines = []
    for obj in section["objects"]:
        name = obj["object"]
        if "error" in obj:
            lines.append(f"{name}: error {obj['error']}")
            continue
        if obj["record_count"] == 0:
            lines.append(f"{name}: no records, fields not checked")
            continue
        unused = [f["name"] for f in obj["fields"] if f["status"] == "unused"]
        line = f"{name}: {len(unused)} of {_plural(len(obj['fields']), 'custom field')} unused"
        if unused:
            shown = ", ".join(unused[:FIELD_NAMES_SHOWN])
            more = len(unused) - FIELD_NAMES_SHOWN
            line += f" ({shown}{f', +{more} more' if more > 0 else ''})"
        for status, word in (("skipped", "skipped"), ("error", "errored")):
            count = sum(1 for f in obj["fields"] if f["status"] == status)
            if count:
                line += f", {count} {word}"
        lines.append(line)
    return lines


def _console_users(section):
    idle_total = len(section["idle_users"])
    lines = [
        f"{section['active_count']} active, {idle_total} idle, "
        f"{section['deactivated_count']} deactivated"
    ]
    for lic in section["licenses"]:
        if lic["idle"]:
            if lic["total"] is None:
                seats = "seats unknown"
            else:
                seats = f"{lic['used']:,} of {lic['total']:,} seats used"
            lines.append(f"{lic['name']}: {lic['idle']} idle, {seats}")
    return lines


def _console_flows(section):
    log = section["error_log"]
    if not log["available"]:
        lines = ["FlowInterviewLog: not available in this org"]
    elif not log["flows"]:
        lines = ["FlowInterviewLog: no errors logged (also empty if usage data collection is off)"]
    else:
        total = sum(f["errors"] for f in log["flows"])
        lines = [
            f"FlowInterviewLog: {_plural(total, 'error')} in {_plural(len(log['flows']), 'flow')}"
        ]
        for flow in log["flows"][:FLOWS_SHOWN]:
            lines.append(f"  {flow['flow']}: {flow['errors']}, last {flow['last_seen'][:10]}")

    failed = section["failed_interviews"]
    if failed["available"]:
        count = _plural(len(failed["interviews"]), "interview")
        lines.append(f"FlowInterview: {count} in Error status")
    else:
        lines.append("FlowInterview: not available in this org")
    return lines


def _console_permissions(section):
    return [
        f"{p['permission']}: {_plural(p['user_count'], 'user')}" for p in section["permissions"]
    ]


def _console_validation_rules(section):
    active = sum(o["active"] for o in section["objects"])
    inactive = sum(o["inactive"] for o in section["objects"])
    return [
        f"{_plural(active + inactive, 'rule')} on {_plural(len(section['objects']), 'object')} "
        f"({active} active, {inactive} inactive)"
    ]


def _console_limits(section):
    lines = []
    for lim in section["limits"]:
        if lim["name"] == "DailyApiRequests" or lim["flagged"]:
            line = f"{lim['name']}: {lim['used']:,} of {lim['max']:,} ({lim['percent']}%)"
            lines.append(line + (" FLAGGED" if lim["flagged"] else ""))
    return lines


# HTML

CSS = """
body { font-family: -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; margin: 2rem;
       color: #1f2933; max-width: 70rem; }
h1 { font-size: 1.5rem; margin-bottom: 0.25rem; }
h2 { font-size: 1.2rem; margin-top: 2rem; border-bottom: 1px solid #cbd2d9; }
h3 { font-size: 1rem; margin-bottom: 0.25rem; }
.meta, .note { color: #52606d; }
table { border-collapse: collapse; margin: 0.5rem 0 1rem; font-size: 0.9rem; }
th, td { border: 1px solid #cbd2d9; padding: 0.3rem 0.6rem; text-align: left;
         vertical-align: top; }
th { background: #f0f4f8; }
td.num { text-align: right; }
.flag, .error { color: #b42318; font-weight: bold; }
"""


def render_html(report: dict) -> str:
    sections, options = report["sections"], report["options"]
    parts = [
        ("Unused custom fields", sections["fields"], _html_fields),
        (
            f"Inactive and idle users (no login in {options['idle_days']} days)",
            sections["users"],
            _html_users,
        ),
        (f"Flow errors (last {options['flow_days']} days)", sections["flows"], _html_flows),
        ("High-risk permissions", sections["permissions"], _html_permissions),
        ("Validation rules", sections["validation_rules"], _html_validation_rules),
        ("API and org limits", sections["limits"], _html_limits),
    ]
    body = []
    for title, section, render in parts:
        body.append(f"<h2>{escape(title)}</h2>")
        if "error" in section:
            body.append(_error(section["error"]))
        else:
            body.append(render(section))
    body_html = "\n".join(body)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>sf-org-health report: {escape(report["instance_url"])}</title>
<style>{CSS}</style>
</head>
<body>
<h1>sf-org-health report</h1>
<p class="meta">Org: {escape(report["instance_url"])}<br>
API version: {escape(report["api_version"])}<br>
Scanned: {escape(report["scanned_at"])}</p>
{body_html}
</body>
</html>
"""


def _error(message):
    return f'<p class="error">Error: {escape(message)}</p>'


def _p(text):
    return f'<p class="note">{escape(text)}</p>'


def _table(headers, rows):
    head = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(_cell(v) for v in row) + "</tr>\n" for row in rows)
    return f"<table>\n<tr>{head}</tr>\n{body}</table>"


def _cell(value):
    if value is None:
        return "<td></td>"
    if isinstance(value, int | float) and not isinstance(value, bool):
        return f'<td class="num">{value:,}</td>'
    return f"<td>{escape(str(value))}</td>"


def _html_fields(section):
    out = []
    for obj in section["objects"]:
        out.append(f"<h3>{escape(obj['object'])}</h3>")
        if "error" in obj:
            out.append(_error(obj["error"]))
        elif obj["record_count"] == 0:
            out.append(_p("No records, so fields were not checked."))
        else:
            out.append(_p(f"{obj['record_count']:,} records."))
            rows = [
                [
                    f["name"],
                    f["label"],
                    f["type"],
                    f["populated"],
                    f["percent"],
                    f"{f['status']}: {f['detail']}" if f["detail"] else f["status"],
                ]
                for f in obj["fields"]
            ]
            headers = ["Field", "Label", "Type", "Populated", "Fill %", "Status"]
            out.append(_table(headers, rows))
    return "\n".join(out)


def _html_users(section):
    licenses = [
        [lic["name"], lic["used"], lic["total"], lic["idle"]] for lic in section["licenses"]
    ]
    idle = [
        [u["name"], u["username"], u["profile"], u["license"], _when(u["last_login"])]
        for u in section["idle_users"]
    ]
    return "\n".join(
        [
            _p(
                f"{section['active_count']} active, {len(section['idle_users'])} idle, "
                f"{section['deactivated_count']} deactivated. Internal (Standard) users only."
            ),
            _table(["License", "Seats used", "Seats total", "Idle users"], licenses),
            "<h3>Idle users</h3>",
            _table(["Name", "Username", "Profile", "License", "Last login"], idle),
        ]
    )


def _when(value):
    return "never" if value is None else value[:16].replace("T", " ")


def _html_flows(section):
    log = section["error_log"]
    out = ["<h3>FlowInterviewLog</h3>"]
    if not log["available"]:
        out.append(_p("Not available in this org (INVALID_TYPE)."))
    elif not log["flows"]:
        out.append(_p("No errors logged. This is also empty if flow usage data collection is off."))
    else:
        rows = [
            [
                f["flow"],
                f["errors"],
                ", ".join(str(v) for v in f["versions"]),
                _when(f["last_seen"]),
            ]
            for f in log["flows"]
        ]
        out.append(_table(["Flow", "Errors", "Versions", "Last seen (UTC)"], rows))

    failed = section["failed_interviews"]
    out.append("<h3>FlowInterview records in Error status</h3>")
    if not failed["available"]:
        out.append(_p("Not available in this org (INVALID_TYPE)."))
    else:
        rows = [
            [i["label"], i["current_element"], i["error"], _when(i["created"]), i["id"]]
            for i in failed["interviews"]
        ]
        headers = ["Interview", "Current element", "Error", "Created (UTC)", "Id"]
        out.append(_table(headers, rows))
    return "\n".join(out)


def _html_permissions(section):
    by_perm = [
        [p["permission"], p["user_count"], "; ".join(p["sources"])] for p in section["permissions"]
    ]
    by_user = [
        [u["name"], u["username"], ", ".join(u["permissions"]), "; ".join(u["sources"])]
        for u in section["users"]
    ]
    return "\n".join(
        [
            _table(["Permission", "Active users", "Granted by"], by_perm),
            "<h3>By user</h3>",
            _table(["Name", "Username", "Permissions", "Granted by"], by_user),
        ]
    )


def _html_validation_rules(section):
    rows = [[o["object"], o["active"], o["inactive"]] for o in section["objects"]]
    return _table(["Object", "Active", "Inactive"], rows)


def _html_limits(section):
    rows = [
        [
            lim["name"],
            lim["used"],
            lim["max"],
            lim["percent"],
            f"{LIMIT_WARNING_PERCENT}% or more" if lim["flagged"] else "",
        ]
        for lim in section["limits"]
    ]
    return _table(["Limit", "Used", "Max", "% used", "Flag"], rows)
