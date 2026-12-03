# sf-org-health

A read-only command line scan of one Salesforce org. It pulls the numbers I look at before a
cleanup project or an audit, so I'm not clicking through Setup for an afternoon:

1. Custom fields on the objects you name that have no data in them.
2. Deactivated users, and active licensed users who haven't logged in for a while, next to how
   many seats each license has.
3. Flow errors, from the parts of the flow error history the API actually exposes.
4. Active users who hold high-risk system permissions, and which profile, permission set or
   permission set group gives it to them.
5. Validation rule counts per object, active and inactive.
6. API and org limits, with anything at 80% or more flagged.

It writes a short console summary, `report.html` (one static page, no JavaScript, no external
files) and `report.json` with the same data.

## What it doesn't do

- It doesn't change anything. The client only sends GET requests. It won't delete a field,
  deactivate a user or remove a permission; it tells you where to look.
- It doesn't check whether a field is referenced in Apex, flows, reports, layouts or
  integrations. The API for that (`MetadataComponentDependency`) is beta and capped, so it's
  out of scope. Use "Where is this used?" on the field in Setup before you delete anything.
- It doesn't log in for you. There is no OAuth flow; you hand it an access token (see below).
- It covers internal users only (`UserType = 'Standard'`). Experience Cloud and other external
  users are not counted.
- One org per run, one point in time. There's no history or trending.

## Requirements and setup

Python 3.11 or newer. The only runtime dependency is `httpx`.

From a checkout of this repo:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

That puts an `sfoh` command in the venv.

## Configuration

Everything comes from environment variables. `.env.example` lists them, but `sfoh` does not
read `.env` files; export the values in your shell.

| Variable | Required | Notes |
| --- | --- | --- |
| `SF_INSTANCE_URL` | yes | `https://yourdomain.my.salesforce.com`, no path |
| `SF_ACCESS_TOKEN` | yes | a session or OAuth access token |
| `SF_API_VERSION` | no | defaults to `62.0` |

The easiest way to get a token is the Salesforce CLI, if you've already authorized the org with
`sf org login web --alias myorg`:

```sh
export SF_INSTANCE_URL=$(sf org display --target-org myorg --json | jq -r .result.instanceUrl)
export SF_ACCESS_TOKEN=$(sf org display --target-org myorg --json | jq -r .result.accessToken)
```

`sfoh` never prints the token or writes it to the report files. The token is a live session for
that user, so treat it like a password and don't paste it into tickets or commit it.

Missing or malformed config prints a message and exits with code 2.

## Required permissions

The scan sees what the running user sees, so the results are only as complete as that user's
access. What I'd expect it to need:

- **API Enabled.** Nothing works without it.
- **View Setup and Configuration.** For the Tooling API `ValidationRule` query, `UserLicense`,
  and `PermissionSetAssignment` / `PermissionSet`.
- **View All Data** (or Modify All Data), in practice. `SELECT COUNT()` respects sharing, so
  without it a field can look unused because the populated records belong to someone else.
  It also avoids gaps in the `User` and `PermissionSetAssignment` results in orgs that restrict
  user visibility.
- **Field-level security.** Fields the user can't read don't appear in describe at all, so
  they are silently not checked. Run as a user who can read every field you care about.
- **Flow usage data.** `FlowInterviewLog` only has rows if "Collect flow usage data" is turned on
  in Process Automation Settings. Without View All Data, the user only sees logs for flows they
  ran themselves.

I'd use a dedicated audit user: a profile cloned from Read Only, plus API Enabled, View Setup
and Configuration and View All Data, and no Modify All Data. That user will show up under View
All Data in the permissions section, which is correct.

Not confirmed: whether `FlowInterview`, `FlowInterviewLog` and `/limits` need anything beyond
the above (Manage Flow, for example). If a section comes back with `INSUFFICIENT_ACCESS`, that's
the place to look.

## Usage

```sh
sfoh scan
sfoh scan --objects Account,Opportunity,Invoice__c --idle-days 60 --flow-days 14 --out-dir ./audit
```

| Flag | Default | |
| --- | --- | --- |
| `--objects` | `Account,Contact,Opportunity,Case,Lead` | objects to check for unused fields |
| `--idle-days` | `90` | active users with no login in this many days count as idle |
| `--flow-days` | `30` | how far back to look in `FlowInterviewLog` |
| `--out-dir` | `./sfoh-report` | where `report.json` and `report.html` go |

Each check runs on its own. If one fails (a permission error, a query timeout), the report
records the error for that section and the rest still run.

Exit codes: `0` every check ran, `1` at least one check failed, `2` bad arguments or config.
What the scan finds never changes the exit code.

## Worked example

This is the console summary for the fake org in `tests/fixtures` ("Lakeside Supply Co"). It is
the real output of `python tests/example_scan.py`, and a test fails if the two drift apart.
`sfoh scan` prints the same summary followed by the paths it wrote.

<!-- example-output -->
```text
sf-org-health: https://lakeside-supply.my.salesforce.com
API v62.0, scanned 2026-12-01T09:00:00Z

Unused custom fields
  Account: 2 of 5 custom fields unused (Fax_Opt_Out_Date__c, Legacy_ERP_Id__c), 1 skipped
  Contact: 0 of 2 custom fields unused
  Opportunity: 1 of 4 custom fields unused (Old_Promo_Code__c), 1 errored
  Case: no records, fields not checked
  Lead: 0 of 1 custom field unused

Users (idle = active, no login in 90 days)
  11 active, 5 idle, 23 deactivated
  Salesforce: 3 idle, 8 of 10 seats used
  Salesforce Platform: 2 idle, 3 of 5 seats used

Flow errors (last 30 days)
  FlowInterviewLog: 5 errors in 2 flows
    Order_Sync_After_Save: 4, last 2026-11-28
    Lead_Assignment_Router: 1, last 2026-11-14
  FlowInterview: 1 interview in Error status

High-risk permissions (active users)
  ModifyAllData: 3 users
  ViewAllData: 5 users
  AuthorApex: 3 users
  ManageUsers: 2 users
  CustomizeApplication: 3 users
  ManageProfilesPermissionsets: 2 users

Validation rules
  14 rules on 4 objects (11 active, 3 inactive)

Limits (flagged at 80% used)
  DailyApiRequests: 2,616 of 115,000 (2.3%)
  DataStorageMB: 4,301 of 5,120 (84.0%) FLAGGED
```

What a reader of that report would do next:

- `Legacy_ERP_Id__c`, `Fax_Opt_Out_Date__c` and `Old_Promo_Code__c` have no data. Check where
  they're used before deleting.
- `Account_Notes__c` is a long text area. SOQL can't filter on those, so it was skipped.
- `Opportunity.Ship_Via__c` hit `QUERY_TIMEOUT`. The field shows as errored; the rest of
  Opportunity was still checked.
- Case has no records, so its fields weren't called unused.
- Five idle users are holding five seats.
- Data storage is at 84%.

## The queries

All queries are module-level constants in [`src/sf_org_health/checks.py`](src/sf_org_health/checks.py):

| Constant | Used for |
| --- | --- |
| `TOTAL_COUNT_QUERY` | `SELECT COUNT() FROM {object}` |
| `POPULATED_COUNT_QUERY` | `SELECT COUNT() FROM {object} WHERE {field} != null` |
| `CHECKBOX_COUNT_QUERY` | `SELECT COUNT() FROM {object} WHERE {field} = true` |
| `ACTIVE_USERS_QUERY` | active Standard users with last login, profile and license |
| `DEACTIVATED_USERS_QUERY` | count of inactive Standard users |
| `LICENSES_QUERY` | `UserLicense` seats used and total |
| `FLOW_ERROR_LOG_QUERY` | `FlowInterviewLog` rows with `InterviewStatus = 'Error'` |
| `FAILED_INTERVIEWS_QUERY` | `FlowInterview` rows with `InterviewStatus = 'Error'`, with the `Error` detail |
| `PERMISSION_ASSIGNMENTS_QUERY` | `PermissionSetAssignment` rows granting any of `HIGH_RISK_PERMISSIONS` |
| `VALIDATION_RULES_QUERY` | Tooling API, `SELECT EntityDefinition.QualifiedApiName, Active FROM ValidationRule` |

Fields come from `GET /sobjects/{object}/describe`, limits from `GET /limits`.

The high-risk permissions are `ModifyAllData`, `ViewAllData`, `AuthorApex`, `ManageUsers`,
`CustomizeApplication` and `ManageProfilesPermissionsets`. Every user's profile is backed by a
permission set and assigned through a `PermissionSetAssignment` row, so one query covers
profiles, permission sets and permission set groups.

## Limits and caveats

**Unused fields**

- Only custom fields that aren't formulas or roll-up summaries. Calculated values have no
  meaningful fill rate.
- Checkboxes count as populated when true, because a checkbox is never null.
- Long text, rich text and other fields that can't be filtered are listed as "skipped: not
  filterable".
- It costs one API call per field, plus two per object. Five objects with 150 custom fields
  each is about 760 calls.
- `COUNT()` with a non-selective filter can time out on very large objects. That field is
  recorded as errored and the scan moves on.
- Populated doesn't mean used. A default value, an old integration or a field update can fill a
  field nobody reads.
- Zero populated doesn't mean safe to delete. See "What it doesn't do".

**Users**

- Idle means `LastLoginDate` is empty or older than `--idle-days`.
- API and OAuth logins update `LastLoginDate`, so most integration users look active. Service
  accounts that never log in interactively, or that authenticate in ways that don't record a
  login, will show as idle. Those need judgment, not deactivation.
- Frozen users are still active and still hold a license, so they show up as idle.

**Flows**

- Flow fault emails and the Paused and Failed Flow Interviews page in Setup are not fully exposed
  through the API. This reports what is queryable:
  - `FlowInterviewLog` error rows for interviews started in the last `--flow-days` days, grouped
    by flow. These exist only if flow usage data collection is on. "No errors logged" can mean
    either no errors or collection is off; "not available" means the org returned `INVALID_TYPE`.
  - `FlowInterview` records in Error status that are still in the org, with the fault message
    (HTML and JSON only).
- `FlowInterviewLog` covers screen flows only. Record-triggered and autolaunched flow failures
  show up only as `FlowInterview` records (if the failed interview was kept) or in fault emails.

**Permissions**

- Only the six system permissions above. Object-level "Modify All" and "View All" on individual
  objects aren't checked.

**Limits**

- `/limits` is a snapshot. `DailyApiRequests` is a rolling 24 hours, and the scan itself uses
  API calls.
- Entries with a max of 0 (features the org doesn't have) are left out.

## Unverified against a live org

The tests run against recorded-style fixtures, not a real org. These are the assumptions I'm
least sure of:

- `Profile.UserLicense.Name` as a relationship path from `User`.
- `FlowInterviewLog`: whether an org without usage collection returns `INVALID_TYPE` or just no
  rows.
- `FlowInterview`: which errored interviews are kept as records.
- `PermissionSet.Type = 'Group'` for permission set group assignments, and what `Label` holds
  for the aggregate permission set behind a group (it may not be the group's own label).
- The Tooling API accepting `ValidationRule` with `EntityDefinition.QualifiedApiName` and no
  `WHERE` clause.
- Whether geolocation and address custom fields come back as filterable in describe.
- The permissions needed for `FlowInterview`, `FlowInterviewLog` and `/limits`.
- `sf org display --json` returning `accessToken`. Some CLI versions may warn about or change how
  the token is shown.

## Development

```sh
pip install -e ".[dev]"
ruff check .
ruff format --check .
pytest -q
```

Tests run offline. `tests/fake_org.py` serves the JSON in `tests/fixtures` through
`httpx.MockTransport`.

## License

MIT. See [LICENSE](LICENSE).
