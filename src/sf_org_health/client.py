import httpx

from .config import Config


class SalesforceError(Exception):
    def __init__(self, status: int | None, error_code: str, message: str):
        super().__init__(f"{error_code}: {message}")
        self.status = status
        self.error_code = error_code
        self.message = message


class SalesforceClient:
    """GET-only client for the REST and Tooling APIs.

    There is no retry logic on purpose: Salesforce reports REQUEST_LIMIT_EXCEEDED
    as a 403, and retrying only burns more of the daily allowance.
    """

    def __init__(self, config: Config, transport: httpx.BaseTransport | None = None):
        self._instance_url = config.instance_url
        self._base = f"{config.instance_url}/services/data/v{config.api_version}"
        self._http = httpx.Client(
            headers={
                "Authorization": f"Bearer {config.access_token}",
                "Accept": "application/json",
            },
            transport=transport,
            timeout=120,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def get(self, path: str, params: dict | None = None):
        return self._get(self._base + path, params)

    def query(self, soql: str) -> list[dict]:
        return self._query_all("/query", soql)

    def tooling_query(self, soql: str) -> list[dict]:
        return self._query_all("/tooling/query", soql)

    def count(self, soql: str) -> int:
        """Run a SELECT COUNT() query. The count comes back in totalSize, records is empty."""
        return self.get("/query", {"q": soql})["totalSize"]

    def _query_all(self, path: str, soql: str) -> list[dict]:
        page = self.get(path, {"q": soql})
        records = list(page["records"])
        while not page["done"]:
            # nextRecordsUrl is a path that already includes /services/data/vXX.X
            page = self._get(self._instance_url + page["nextRecordsUrl"])
            records.extend(page["records"])
        return records

    def _get(self, url: str, params: dict | None = None):
        try:
            response = self._http.get(url, params=params)
        except httpx.HTTPError as exc:
            raise SalesforceError(None, "CONNECTION_ERROR", str(exc)) from exc
        if response.is_success:
            return response.json()
        raise _error_from(response)


def _error_from(response: httpx.Response) -> SalesforceError:
    # Salesforce error bodies are a list: [{"message": "...", "errorCode": "..."}]
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, list) and body and isinstance(body[0], dict):
        first = body[0]
        return SalesforceError(
            response.status_code,
            first.get("errorCode", f"HTTP_{response.status_code}"),
            first.get("message", ""),
        )
    return SalesforceError(
        response.status_code, f"HTTP_{response.status_code}", response.text[:200]
    )
