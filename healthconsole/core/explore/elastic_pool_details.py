"""A SQL elastic pool's Details for an incident: its size in words, each limit against the last hour and 24 h, which
databases use it most (one metric read split by database: each one's share of the pool), a database held at its own
cap, and every database in it. Names and numbers only, from what Reader sees."""
from datetime import timedelta

from ..arm import kql_string
from .. import ids
from ..model import WARNING
from .details_parts import Reads, fact, peak
from .scale_rules import plural
from .sql_details import DTU_TIERS, STATUS, limit_names, load_section
from .sql_server import RESTING

SHOWN = 10  # busiest databases listed as facts; every one is in the table
CAP_AT = 95  # % of its per-database cap in the last hour: held back though the pool may have room


def sections(client, row, tolerant):
    """Pool, Load against its limits, Busiest databases, Databases."""
    day = Reads(client, row, tolerant, window=timedelta(hours=24))
    dtu = (row.get("sku") or {}).get("tier") in DTU_TIERS
    names = limit_names(row)
    *limits, shares, databases = Reads.all(
        *[lambda m=m: day.series(m, "Maximum", "PT5M") for m in names],
        lambda: day.series("dtu_consumption_percent" if dtu else "cpu_percent", "Maximum", "PT5M",
                           "DatabaseResourceId eq '*'", top=100, refused=None),
        lambda: day.query("Resources | where type =~ 'microsoft.sql/servers/databases'"
                          f" | where tolower(tostring(properties.elasticPoolId)) == {kql_string(ids.normalise(row['id']))}"
                          " | project id, name, properties"))
    hour_start = day.now - timedelta(hours=1)
    per_db = _shares(shares)
    return [_pool(row, databases, dtu), load_section(row, dict(zip(names, limits)), hour_start),
            _busiest(row, per_db, hour_start, dtu, {d["name"].lower(): d["name"] for d in databases or []}),
            _databases(databases, per_db)]


def _unit(dtu):
    return "eDTUs" if dtu else "vCores"


def _pool(row, databases, dtu):
    props, sku = row.get("properties") or {}, row.get("sku") or {}
    per = props.get("perDatabaseSettings") or {}
    down = [f"{d['name']} ({(d.get('properties') or {}).get('status')})" for d in databases or []
            if (d.get("properties") or {}).get("status") not in RESTING]
    facts = [fact("State", props.get("state")),
             fact("Size", f"{sku.get('tier')}, {sku.get('capacity'):,} {_unit(dtu)}" if sku.get("capacity") else sku.get("name")),
             fact("Each database gets", f"{per.get('minCapacity', 0):g} to {per.get('maxCapacity', 0):g} {_unit(dtu)}"
                  if per else None),
             fact("Max size", f"{props['maxSizeBytes'] / 2**30:,.0f} GiB" if props.get("maxSizeBytes") else None),
             fact("Databases", "not readable" if databases is None else f"{len(databases)}")]
    if down:
        facts.append(fact("Not online", ", ".join(down), WARNING))
    return {"title": "Pool", "facts": facts}


def _shares(series):
    """{database name: its series} from the pool's split metric; None when the read was refused."""
    if series is None:
        return None
    return {ids.name_of(s["dims"].get("databaseresourceid") or s["label"]).lower(): s for s in series}


def _cap(row):
    """Its per-database cap as a share of the pool (%), or None when a database may use the whole pool."""
    capacity = (row.get("sku") or {}).get("capacity")
    most = ((row.get("properties") or {}).get("perDatabaseSettings") or {}).get("maxCapacity")
    return 100 * most / capacity if capacity and most and most < capacity else None


def _busiest(row, per_db, hour_start, dtu, names):
    title, label = "Busiest databases", "DTU" if dtu else "CPU"
    if per_db is None:
        return {"title": title, "facts": [fact("Databases", "not readable")]}
    cap = _cap(row)
    found = sorted(((peak([s], hour_start), peak([s]), name) for name, s in per_db.items()),
                   key=lambda x: (-(x[0] or 0), -(x[1] or 0)))
    facts = []
    for recent, worst, name in [f for f in found if f[1]][:SHOWN]:
        capped = cap is not None and recent is not None and recent >= cap * CAP_AT / 100
        words = (f"{recent or 0:.0f}% of the pool's {label} at most in the last hour, {worst:.0f}% in 24 h"
                 + (f"; at its own cap ({cap:.0f}% of the pool): it can't use more though the pool may have room"
                    if capped else ""))
        facts.append(fact(names.get(name, name), words, WARNING if capped else None))
    return {"title": title, "facts": facts or [fact("Databases", "none used the pool in 24 h")], "note": (
        f"From Azure Monitor: each database's share of the pool's {label}, its highest 5 minutes. When the pool is at "
        "its limit (Load, above), these are the databases using it. A database at its per-database cap is yellow.")}


def _databases(databases, per_db):
    if databases is None:
        return {"title": "Databases", "facts": [fact("Databases", "not readable")]}
    rows = []
    for d in sorted(databases, key=lambda d: d["name"].lower()):
        props = d.get("properties") or {}
        worst = peak([per_db[d["name"].lower()]]) if per_db and d["name"].lower() in per_db else None
        rows.append([d["name"], STATUS.get(props.get("status"), (None, props.get("status")))[1].split(":")[0],
                     None if worst is None else f"{worst:.0f}% of the pool",
                     f"{props['maxSizeBytes'] / 2**30:,.0f} GiB" if props.get("maxSizeBytes") else None])
    return {"title": f"Databases ({len(databases)})", "facts": [] if rows else [fact("Databases", "none")],
            "note": f"{plural(len(rows), 'database')} share this pool's limits. Each one's own Details show its "
                    "connections, errors and tuning." if rows else None,
            "table": {"columns": ["Database", "Status", "Busiest 5 minutes (24 h)", "Max size"], "rows": rows} if rows else None}
