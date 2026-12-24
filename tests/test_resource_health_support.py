from datetime import datetime, timezone

from healthconsole.core import health
from healthconsole.core.arm import ArmClient
from healthconsole.core.explore import activity
from tests.conftest import SUB, FakeTokens
from tests.test_arm import FakeResponse

NET = f"/subscriptions/{SUB}/resourceGroups/rg/providers/Microsoft.Network/virtualNetworks"
DB = f"/subscriptions/{SUB}/resourceGroups/rg/providers/Microsoft.Sql/servers/sql/databases"
SINCE = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Answering:
    """422 with `code` for any path holding `part`; 200 otherwise. Records what was asked."""

    def __init__(self, part, code):
        self.part, self.code, self.asked = part, code, []

    def request(self, method, url, **kwargs):
        self.asked.append(url.split("/providers/Microsoft.ResourceHealth")[0].replace("https://management.azure.com", ""))
        if self.part in url:
            return FakeResponse(422, {"code": self.code, "message": "Resource type not supported."})  # Azure's shape
        return FakeResponse(200, {"properties": {"availabilityState": "Available"}, "value": []})


def test_a_type_azure_does_not_support_is_not_asked_again_for_any_resource_of_it():
    session = Answering("virtualNetworks", "UnsupportedResourceType")
    client = ArmClient(FakeTokens(), session=session)
    assert health.resource_health(client, f"{NET}/one") is None
    assert health.resource_health(client, f"{NET}/two") is None
    assert activity.health_history(client, f"{NET}/three", SINCE) == []
    assert session.asked == [f"{NET}/one"]
    assert health.resource_health(client.fresh(), f"{NET}/two") is None  # Refresh asks again
    assert session.asked[-1] == f"{NET}/two"


def test_an_unsupported_resource_is_remembered_alone_and_its_siblings_are_still_asked():
    session = Answering("databases/master", "UnsupportedResourceName")
    client = ArmClient(FakeTokens(), session=session)
    assert health.resource_health(client, f"{DB}/master") is None
    assert health.resource_health(client, f"{DB}/master") is None
    assert health.resource_health(client, f"{DB}/orders")["properties"]["availabilityState"] == "Available"
    assert session.asked == [f"{DB}/master", f"{DB}/orders"]


def test_any_other_422_is_not_reported_but_asked_again():
    session = Answering("virtualNetworks", "SomethingElse")
    client = ArmClient(FakeTokens(), session=session)
    assert health.resource_health(client, f"{NET}/one") is None
    assert health.resource_health(client, f"{NET}/two") is None
    assert session.asked == [f"{NET}/one", f"{NET}/two"]


def test_an_error_s_code_and_message_are_read_with_or_without_the_error_wrapper():
    from healthconsole.core.arm import _error_code, _error_message
    bare = FakeResponse(422, {"code": "UnsupportedResourceType", "message": "Resource type not supported."})
    wrapped = FakeResponse(403, {"error": {"code": "AuthorizationFailed", "message": "no access"}})
    assert (_error_code(bare), _error_message(bare)) == ("UnsupportedResourceType", "Resource type not supported.")
    assert (_error_code(wrapped), _error_message(wrapped)) == ("AuthorizationFailed", "no access")


def test_a_subscription_without_resource_health_registered_is_not_asked_again():
    import pytest
    from healthconsole.core.arm import ArmError
    other = "22222222-2222-2222-2222-222222222222"

    class NotRegistered(Answering):
        def request(self, method, url, **kwargs):
            self.asked.append(url.split("/providers/Microsoft.ResourceHealth")[0].replace("https://management.azure.com", ""))
            if SUB in url:
                return FakeResponse(409, {"code": "AuthError", "message": "Make sure the resource provider has been registered"})
            return FakeResponse(200, {"properties": {"availabilityState": "Available"}, "value": []})

    session = NotRegistered("", "")
    client = ArmClient(FakeTokens(), session=session)
    with pytest.raises(ArmError) as first:
        health.resource_health(client, f"{DB}/one")
    with pytest.raises(ArmError) as second:  # Overview still says why
        health.resource_health(client, f"{NET}/two")
    assert first.value.status == second.value.status == 409 and "registered" in str(second.value)
    assert activity.health_history(client, f"{NET}/three", SINCE) == []  # the history tolerates it, as before
    other_net = NET.replace(SUB, other)
    assert health.resource_health(client, f"{other_net}/four")["properties"]["availabilityState"] == "Available"
    assert session.asked == [f"{DB}/one", f"{other_net}/four"]
    with pytest.raises(ArmError):
        health.resource_health(client.fresh(), f"{NET}/two")
    assert session.asked[-1] == f"{NET}/two"
