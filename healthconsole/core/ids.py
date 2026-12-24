"""Parsing Azure resource IDs. Everything keys off the lowercased ID, since ARM
is inconsistent about casing between listings and a resource's own properties."""
import re

# Matches a resource ID anywhere inside a property value or key.
RESOURCE_ID_PATTERN = re.compile(
    r"/subscriptions/[0-9a-fA-F-]{36}"
    r"/resourceGroups/[^/\"'\s]+"
    r"/providers/[^\"'\s]+",
    re.IGNORECASE,
)

_PROVIDERS_SPLIT = re.compile(r"/providers/", re.IGNORECASE)

# "/subscriptions/s/resourceGroups/r/providers/ns/type/name" split on "/".
TOP_LEVEL_ID_SEGMENTS = 9


def normalise(resource_id):
    return (resource_id or "").rstrip("/").lower()


def _segments(resource_id):
    return [part for part in (resource_id or "").split("/") if part]


def name_of(resource_id):
    segments = _segments(resource_id)
    return segments[-1] if segments else ""


def subscription_of(resource_id):
    segments = _segments(resource_id)
    for index, segment in enumerate(segments):
        if segment.lower() == "subscriptions" and index + 1 < len(segments):
            return segments[index + 1].lower()
    return ""


def resource_group_of(resource_id):
    segments = _segments(resource_id)
    for index, segment in enumerate(segments):
        if segment.lower() == "resourcegroups" and index + 1 < len(segments):
            return segments[index + 1]
    return ""


def resource_type_of(resource_id):
    """`microsoft.web/sites`, or `microsoft.sql/servers/databases` for a nested type."""
    parts = _PROVIDERS_SPLIT.split(resource_id or "")
    if len(parts) < 2:
        return ""
    segments = [segment for segment in parts[-1].split("/") if segment]
    if len(segments) < 2:
        return ""
    namespace, tail = segments[0], segments[1:]
    return "/".join([namespace] + tail[0::2]).lower()


def parent_of(resource_id):
    """The ID one type/name pair up, or None for a top-level resource."""
    segments = normalise(resource_id).split("/")
    if len(segments) <= TOP_LEVEL_ID_SEGMENTS:
        return None
    return "/".join(segments[:-2])


def top_level(resource_id):
    segments = normalise(resource_id).split("/")
    return "/".join(segments[:TOP_LEVEL_ID_SEGMENTS])


def _walk(value, found):
    """IDs hide in values and in dict keys (how user-assigned identities are encoded)."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                found.update(RESOURCE_ID_PATTERN.findall(key))
            _walk(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk(item, found)
    elif isinstance(value, str):
        found.update(RESOURCE_ID_PATTERN.findall(value))


def referenced_ids(row):
    found = set()
    for key in ("properties", "identity", "managedBy"):
        _walk(row.get(key), found)
    own = normalise(row.get("id"))
    parent = parent_of(own)  # a nested resource (SQL database, Service Bus queue) is linked to its parent by its ID
    return {normalise(candidate) for candidate in found | ({parent} if parent else set())} - {own}
