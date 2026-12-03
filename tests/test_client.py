import httpx
import pytest

from sf_org_health.client import SalesforceClient, SalesforceError
from sf_org_health.config import Config

CONFIG = Config("https://lakeside-supply.my.salesforce.com", "placeholder-token", "62.0")


def client_for(handler):
    return SalesforceClient(CONFIG, httpx.MockTransport(handler))


def test_query_follows_next_records_url_until_done():
    seen = []

    def handler(request):
        seen.append(request)
        if request.url.path == "/services/data/v62.0/query":
            return httpx.Response(
                200,
                json={
                    "totalSize": 3,
                    "done": False,
                    "nextRecordsUrl": "/services/data/v62.0/query/01g000000000001AAA-2000",
                    "records": [{"Id": "1"}, {"Id": "2"}],
                },
            )
        return httpx.Response(200, json={"totalSize": 3, "done": True, "records": [{"Id": "3"}]})

    records = client_for(handler).query("SELECT Id FROM Account")

    assert [r["Id"] for r in records] == ["1", "2", "3"]
    assert seen[0].url.params["q"] == "SELECT Id FROM Account"
    assert seen[1].url.path == "/services/data/v62.0/query/01g000000000001AAA-2000"
    assert all(r.method == "GET" for r in seen)
    assert all(r.headers["Authorization"] == "Bearer placeholder-token" for r in seen)


def test_tooling_query_and_count_use_their_endpoints():
    def handler(request):
        if request.url.path.endswith("/tooling/query"):
            return httpx.Response(200, json={"totalSize": 1, "done": True, "records": [{}]})
        return httpx.Response(200, json={"totalSize": 42, "done": True, "records": []})

    client = client_for(handler)
    assert client.tooling_query("SELECT Id FROM ValidationRule") == [{}]
    assert client.count("SELECT COUNT() FROM Account") == 42


def test_error_body_is_parsed_into_salesforce_error():
    def handler(request):
        body = [{"message": "sObject type 'Foo__c' is not supported.", "errorCode": "INVALID_TYPE"}]
        return httpx.Response(400, json=body)

    with pytest.raises(SalesforceError) as info:
        client_for(handler).query("SELECT Id FROM Foo__c")

    assert info.value.status == 400
    assert info.value.error_code == "INVALID_TYPE"
    assert str(info.value) == "INVALID_TYPE: sObject type 'Foo__c' is not supported."


def test_non_json_error_falls_back_to_http_status():
    def handler(request):
        return httpx.Response(502, text="Bad Gateway")

    with pytest.raises(SalesforceError, match="HTTP_502: Bad Gateway"):
        client_for(handler).get("/limits")


def test_connection_failure_becomes_salesforce_error():
    def handler(request):
        raise httpx.ConnectError("name resolution failed")

    with pytest.raises(SalesforceError, match="CONNECTION_ERROR"):
        client_for(handler).get("/limits")
