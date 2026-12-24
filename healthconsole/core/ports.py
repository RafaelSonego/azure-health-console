"""What a port in a rule is, from the most specific source down: the team's own names (network.port_names), what a
cluster runs on it, then the well-known table (port_table). A port none of them knows says so, and where to name it."""
from .port_table import KNOWN, SENSITIVE

TEAM, CLUSTER, WELL_KNOWN = "Your settings", "This cluster", "Well-known"
IANA_SEARCH = "iana.org/assignments/service-names-port-numbers (search {})"
INSIDE = 5  # named ports listed inside a range
CLUSTER_USERS = 3  # Services or pods listed for one port


def span(text):
    """(low, high) for "8080" or "30000-32767"; None for "*" or anything that isn't a port."""
    low, _, high = str(text).strip().partition("-")
    try:
        low, high = int(low), int(high or low)
    except ValueError:
        return None
    return (low, high) if 0 < low <= high <= 65535 else None


def table(names):
    """[(low, high, name, detail)] from {port or "low-high": name or (name, detail)}, most specific first."""
    out = []
    for key, value in (names or {}).items():
        found = span(key)
        if found:
            name, detail = value if isinstance(value, tuple) else (value, "")
            out.append((*found, name, detail))
    return sorted(out, key=lambda e: (e[1] - e[0], e[0]))


WELL_KNOWN_TABLE = table(KNOWN)


def _match(entries, low, high):
    """The entry for exactly this span, else (for one port) the narrowest range that holds it."""
    exact = next((e for e in entries if (e[0], e[1]) == (low, high)), None)
    return exact or (next((e for e in entries if e[0] <= low <= e[1]), None) if low == high else None)


def name(port):
    """A port's short well-known name, or "" (Security's findings label risky ports with it)."""
    found = _match(WELL_KNOWN_TABLE, port, port)
    return found[2] if found else ""


class Book:
    """Looks ports up for one page: `team` is network.port_names, `cluster` {port: ["ns/name (how)"]} from what runs
    in a cluster behind the rules."""

    def __init__(self, team=None, cluster=None):
        self.team, self.cluster, self.checked = table(team), cluster or {}, cluster is not None

    def describe(self, text):
        """{port, what, source, note, sensitive} for one rule's port or range; None for "*" and what isn't a port."""
        found = span(text)
        if not found:
            return None
        low, high = found
        team, known, users = _match(self.team, low, high), _match(WELL_KNOWN_TABLE, low, high), self._users(low, high)
        usually = f"Usually {known[2]}: {known[3]}" if known else ""
        if team:
            return self._row(text, team[2], TEAM, team[3] or usually, low, high, users)
        if users and low == high:
            return self._row(text, f"In this cluster: {self._list(users)}", CLUSTER, usually, low, high)
        if known:
            return self._row(text, known[2], WELL_KNOWN, known[3], low, high, users)
        if low < high:
            inside = [f"{e[2]} ({e[0]})" for e in WELL_KNOWN_TABLE if e[0] == e[1] and low <= e[0] <= high]
            if inside and len(inside) == high - low + 1 <= INSIDE:  # 15020-15021: each port by name
                return self._row(text, ", ".join(inside), WELL_KNOWN, "", low, high, users)
            return self._row(text, f"A range of {high - low + 1} ports", WELL_KNOWN if inside else "–",
                             f"Includes {', '.join(inside[:INSIDE])}." if inside else "", low, high, users)
        either = "Nothing in the cluster uses it either. " if self.checked else ""
        return self._row(text, "Not a well-known port", "–", f"{either}Name it in Settings (Port names), or look it up "
                         f"in IANA's registry, {IANA_SEARCH.format(low)}; often it's something else.", low, high)

    def _row(self, text, what, source, note, low, high, users=()):
        """One port's row; cluster users of a port the row names otherwise are added to where it comes from."""
        if users:
            source = f"{source}; {CLUSTER}: {self._list(users)}"
        inside = [p for p in sorted(SENSITIVE) if low <= p <= high]
        warn = SENSITIVE[low] if inside == [low] == [high] else (
            f"Includes ports worth guarding: {', '.join(f'{name(p)} ({p})' for p in inside)}." if inside else "")
        return {"port": str(text), "what": what, "source": source, "sensitive": bool(inside),
                "note": " ".join(x for x in (note, warn) if x)}

    def _users(self, low, high):
        return [u for p, found in sorted(self.cluster.items()) if low <= p <= high for u in found]

    def _list(self, users):
        users = list(dict.fromkeys(users))
        more = len(users) - CLUSTER_USERS
        return ", ".join(users[:CLUSTER_USERS]) + (f" and {more} more" if more > 0 else "")
