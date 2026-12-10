"""Times as the APIs the console reads write them."""


def iso_z(moment):
    """A UTC datetime as Azure Monitor, Kubernetes and Azure's detectors write it: 2026-12-07T14:00:00Z."""
    return moment.isoformat().replace("+00:00", "Z")
