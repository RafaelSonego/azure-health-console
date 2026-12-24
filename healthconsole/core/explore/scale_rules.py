"""An autoscale setting's profiles and rules in words: when each profile applies, its instance range, and for each
rule the metric, the condition and what it does. Read from the setting's own Resource Graph row, so it costs no call."""
import json

from .. import ids
from ..alert_detail import OPERATORS, number, duration

DAYS = {"Monday": "Mon", "Tuesday": "Tue", "Wednesday": "Wed", "Thursday": "Thu", "Friday": "Fri", "Saturday": "Sat",
        "Sunday": "Sun"}


def profile_name(raw):
    """The portal names its default profile in JSON ({"name": ..., "for": "Profile 1"}): say which one it stands in for."""
    try:
        parsed = json.loads(raw) if str(raw or "").startswith("{") else None
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        return raw or ""
    paired = f" (used when “{parsed['for']}” doesn't apply)" if parsed.get("for") else ""
    return f"{parsed.get('name') or 'Default'}{paired}"


def _times(schedule):
    hours, minutes = schedule.get("hours") or [], schedule.get("minutes") or [0]
    return ", ".join(f"{int(h):02d}:{int(m):02d}" for h in hours for m in minutes)


def when(profile):
    """"Every Mon, Fri from 08:00 (Eastern Standard Time)", a date range, or "Always" for a profile with neither."""
    recurrence, fixed = profile.get("recurrence") or {}, profile.get("fixedDate") or {}
    if recurrence:
        schedule = recurrence.get("schedule") or {}
        days = ", ".join(DAYS.get(d, d) for d in schedule.get("days") or []) or "day"
        at = _times(schedule)
        zone = schedule.get("timeZone")
        return f"Every {days}{f' from {at}' if at else ''}{f' ({zone})' if zone else ''}"
    if fixed:
        zone = fixed.get("timeZone")
        return f"From {fixed.get('start', '')[:16].replace('T', ' ')} to {fixed.get('end', '')[:16].replace('T', ' ')}" + \
            (f" ({zone})" if zone else "")
    return "Always, when no scheduled profile applies"


def plural(count, word, many=None):
    """"1 instance", "3 instances"; `many` for a word that doesn't just add an s ("queries")."""
    return f"{count} {word if str(count) == '1' else many or word + 's'}"


def action(scale):
    """"add 2 instances", "remove 10% of instances", "set to 5 instances"."""
    value, kind = scale.get("value") or "", scale.get("type") or ""
    verb = "add" if (scale.get("direction") or "").lower() == "increase" else "remove"
    if kind == "ChangeCount":
        return f"{verb} {plural(value, 'instance')}"
    if kind == "PercentChangeCount":
        return f"{verb} {value}% of instances"
    if kind == "ExactCount":
        return f"set to {plural(value, 'instance')}"
    if kind == "ServiceAllowedNextValue":
        return f"{verb} to the next size the service allows"
    return f"{verb} {value} ({kind})".strip()


def _dimensions(trigger):
    parts = [f"{d.get('DimensionName')} {'is not' if d.get('Operator') == 'NotEquals' else 'is'} {' or '.join(d.get('Values') or [])}"
             for d in trigger.get("dimensions") or [] if d.get("DimensionName")]
    return f", where {' and '.join(parts)}" if parts else ""


def rule(item, target):
    """One rule as {metric, of, condition, then, cooldown}; `of` is "" when it reads the scaled resource itself."""
    trigger, scale = item.get("metricTrigger") or {}, item.get("scaleAction") or {}
    source = trigger.get("metricResourceUri") or ""
    operator = OPERATORS.get(str(trigger.get("operator") or "").lower(), trigger.get("operator") or "")
    per = " per instance" if trigger.get("dividePerInstance") else ""
    condition = (f"{(trigger.get('timeAggregation') or '').lower()}{per} over {duration(trigger.get('timeWindow'))}"
                 f" {operator} {number(trigger.get('threshold'))}{_dimensions(trigger)}").strip()
    return {"metric": trigger.get("metricName") or "", "of": "" if ids.normalise(source) == ids.normalise(target) else
            ids.name_of(source), "of_id": source, "condition": condition, "then": action(scale),
            "cooldown": duration(scale.get("cooldown"))}


def profiles(setting, target):
    """Every profile of one setting: its name, when it applies, its instance range and its rules."""
    out = []
    for profile in setting.get("profiles") or []:
        capacity = profile.get("capacity") or {}
        out.append({"name": profile_name(profile.get("name")), "when": when(profile),
                    "min": capacity.get("minimum"), "default": capacity.get("default"), "max": capacity.get("maximum"),
                    "rules": [rule(r, target) for r in profile.get("rules") or []]})
    return out
