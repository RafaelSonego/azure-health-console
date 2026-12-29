"""Times as the APIs the console reads write them."""
from datetime import datetime


def iso_z(moment):
    """A UTC datetime as Azure Monitor, Kubernetes and Azure's detectors write it: 2026-12-07T14:00:00Z."""
    return moment.isoformat().replace("+00:00", "Z")


def from_iso(text):
    """That text as a datetime, or None when it isn't a time."""
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    except ValueError:
        return None
