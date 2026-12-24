"""An offline stand-in for Azure: one made-up tenant, subscription, resource group and AKS cluster (the kind cluster).
It replaces only the HTTP session and the token; the console's own clients, caches and guards run unchanged."""
import base64
import json
import re
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import scenario

STATE = Path(__file__).parent / ".state"
UNKNOWN_LOG = STATE / "unknown-calls.log"


def _jwt(claims):
    part = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"e30.{part}.demo"


class FakeTokenProvider:
    """The demo identity: a token the console can read its name and tenant from; never sent anywhere real."""

    def __init__(self, tenant_id=None):
        self.tenant_id = tenant_id or scenario.TENANT_ID

    def get_token(self, scope=None):
        return _jwt({"oid": scenario.USER_OID, "tid": scenario.TENANT_ID, "upn": scenario.USER_NAME})

    def refresh(self):
        pass

    @property
    def identity(self):
        from healthconsole.core.credentials import identity_from_token
        return identity_from_token(self.get_token())


class _Raw:
    """A streamed body, as `response.raw` gives one (the price list reads its answer this way)."""

    def __init__(self, data):
        self._data = data

    def read(self, amount=-1, decode_content=True):
        chunk, self._data = (self._data, b"") if amount < 0 else (self._data[:amount], self._data[amount:])
        return chunk


class FakeResponse:
    def __init__(self, status, payload=None, text=None):
        self.status_code = status
        self.ok = status < 400
        self.headers = {}
        self.encoding = "utf-8"
        self._payload = payload
        self.text = text if text is not None else (json.dumps(payload) if payload is not None else "")
        self.content = self.text.encode()
        self.raw = _Raw(self.content)

    def json(self):
        return self._payload if self._payload is not None else json.loads(self.text or "null")

    def raise_for_status(self):
        if not self.ok:
            import requests
            raise requests.HTTPError(f"{self.status_code}", response=self)

    def close(self):
        pass


class FakeAzureSession:
    """Answers ARM, Resource Graph, Log Analytics and Graph requests from `scenario`; anything unknown is logged to
    .state/unknown-calls.log and answered empty, so a page shows nothing rather than breaking."""

    _lock = threading.Lock()

    def request(self, method, url, params=None, json=None, headers=None, **_ignored):
        parts = urlsplit(url)
        query = {k: v[0] for k, v in parse_qs(parts.query).items()}
        query.update(params or {})
        try:
            answer = scenario.answer(method.upper(), parts.netloc.lower(), parts.path, query, json)
        except scenario.Unknown as unknown:
            self._log(method, url, query, json, str(unknown))
            answer = scenario.empty_for(method.upper(), parts.path, json)
        if isinstance(answer, FakeResponse):
            return answer
        status, payload = answer if isinstance(answer, tuple) else (200, answer)
        return FakeResponse(status, payload)

    def mount(self, *_args, **_kwargs):
        pass

    @classmethod
    def _log(cls, method, url, query, body, why):
        STATE.mkdir(exist_ok=True)
        line = {"method": method, "url": url.split("?")[0], "params": query, "why": why}
        if body and body.get("query"):
            line["kql"] = re.sub(r"\s+", " ", body["query"])
        with cls._lock, UNKNOWN_LOG.open("a") as log:
            log.write(json_dumps(line) + "\n")


def json_dumps(value):
    return json.dumps(value, default=str)
