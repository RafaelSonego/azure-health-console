"""A resource Resource Graph still lists but Azure answers 404 for is deleted, not "no access" (seen live: a
job cluster's VMs, NICs and disks, gone minutes before they were opened)."""
import pytest

from healthconsole.core import access, arm, health
from healthconsole.core.arm import AccessDenied, ArmError
from healthconsole.core.explore import details, network_path, scaling
from healthconsole.core.health import HealthOptions
from healthconsole.core.model import UNKNOWN
from tests.conftest import FakeClient, rid

VM = rid("jobs-rg", "Microsoft.Compute/virtualMachines", "vm-gone")


class Refused(FakeClient):
    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        raise AccessDenied(path, "AuthorizationFailed")


class Broken(FakeClient):
    def get(self, path, api_version, params=None, tolerate=(), timeout=None):
        raise ArmError("Azure returned 500: boom", 500)


def test_gone_only_on_a_404():
    assert arm.gone(FakeClient(), VM)  # the fake answers None, as the real client does for a tolerated 404
    assert not arm.gone(Refused(), VM) and not arm.gone(Broken(), VM)
    assert not arm.gone(FakeClient(gets={"/virtualMachines/vm-gone": {"id": VM}}), VM)


def test_overview_says_deleted_not_no_access():
    from tests.test_health import _node
    node = _node()
    node.id, node.readable = VM, False
    health.assess(FakeClient(), [node], HealthOptions(), {})
    assert node.status == UNKNOWN and node.signals[0].name == "deleted" and node.signals[0].detail == access.GONE
    node.signals = []
    health.assess(Refused(), [node], HealthOptions(), {})
    assert node.signals[0].name == "readable" and node.signals[0].detail.startswith("No access")


@pytest.mark.parametrize("read", [
    lambda c: details.details(c, VM)["errors"],
    lambda c: network_path.network_path(c, VM)["errors"],
    lambda c: scaling.scaling(c, VM)["errors"],
])
def test_tabs_say_deleted_not_no_access(read):
    assert read(FakeClient()) == [access.GONE]
    assert read(Refused())[0].startswith("No access")
