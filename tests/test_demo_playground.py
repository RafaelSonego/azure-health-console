"""The demo playground's files agree with each other: names, placement, and what the guide tells people to run."""
import re
from pathlib import Path

import pytest

from demo import scenario
from healthconsole.core import yamlio

DEMO = Path(scenario.__file__).parent
PLAYGROUND = DEMO / "playground"
GUIDE = (DEMO / "GUIDE.md").read_text()
SCENARIOS = (PLAYGROUND / "scenario.sh").read_text()


def load(path):
    return yamlio.load(path.read_text())


def worker_labels():
    return next(n["labels"] for n in load(DEMO / "cluster" / "kind.yaml")["nodes"] if n["role"] == "worker")


def app_objects():
    return {(p["kind"], p["metadata"]["name"]): p for p in yamlio.load_all((PLAYGROUND / "app.yaml").read_text())}


def test_new_relic_gets_the_cluster_name_the_console_looks_up():
    assert load(PLAYGROUND / "newrelic-values.yaml")["global"]["cluster"] == scenario.CLUSTER_ID.rsplit("/", 1)[1]


def test_everything_that_must_run_is_kept_off_the_fake_nodes():
    values = load(PLAYGROUND / "newrelic-values.yaml")
    placed = [values["global"]["nodeSelector"], values["kube-state-metrics"]["nodeSelector"]]
    placed += [o["spec"]["template"]["spec"]["nodeSelector"] for (kind, _), o in app_objects().items() if kind == "Deployment"]
    assert len(placed) == 4
    for selector in placed:
        assert selector and dict(selector).items() <= dict(worker_labels()).items()


def test_hpa_history_and_events_are_collected():
    values = load(PLAYGROUND / "newrelic-values.yaml")
    assert values["kube-state-metrics"]["enabled"] and values["nri-kube-events"]["enabled"]


def test_the_scripts_only_reach_the_demo_cluster():
    for script in PLAYGROUND.glob("*.sh"):
        for line in script.read_text().splitlines():
            if re.search(r"\bkubectl\b", line) and not line.lstrip().startswith("#"):
                assert '--context "$CTX"' in line, f"{script.name}: {line}"
            if re.search(r"\bhelm (upgrade|install|uninstall)\b", line):
                block = script.read_text()[script.read_text().index(line):][:400]
                assert '--kube-context "$CTX"' in block, f"{script.name}: {line}"


def test_the_guide_and_the_help_cover_every_scenario():
    commands = set(re.findall(r"^  ([a-z-]+)\)", SCENARIOS, flags=re.M))
    assert {"normal", "peak", "stuck", "oom", "restart-all", "new-version"} <= commands
    assert {c for c in commands if not re.search(rf"^  {c} ", SCENARIOS.split("TXT")[1], flags=re.M)} == set()
    used = set(re.findall(r"scenario\.sh ([a-z-]+)", GUIDE)) | set(re.findall(r"^\| `([a-z-]+)` \| (?:\d+|as it was) \|", GUIDE, flags=re.M))
    assert used <= commands


@pytest.mark.parametrize("name,rate", [("normal", 3), ("peak", 8), ("stuck", 24), ("oom", 40)])
def test_each_traffic_scenario_does_what_the_guide_says(name, rate):
    objects = app_objects()
    pod = objects[("Deployment", "tickets-api")]["spec"]["template"]["spec"]["containers"][0]["resources"]
    hpa = objects[("HorizontalPodAutoscaler", "tickets-api")]["spec"]
    cpu_ms = int(re.search(r"^ARG CPU_MS=(\d+)", (PLAYGROUND / "app" / "Dockerfile").read_text(), flags=re.M)[1])
    assert re.search(rf"^  {name}\) traffic {rate} ;;", SCENARIOS, flags=re.M)
    assert re.search(rf"^\| `{name}` \| {rate} \|", GUIDE, flags=re.M)
    target = int(pod["requests"]["cpu"][:-1]) * hpa["metrics"][0]["resource"]["target"]["averageUtilization"] / 100
    wanted, most = rate * cpu_ms / target, hpa["maxReplicas"]
    can_serve = most * int(pod["limits"]["cpu"][:-1]) / cpu_ms
    assert {"normal": wanted <= hpa["minReplicas"], "peak": hpa["minReplicas"] < wanted < most,
            "stuck": wanted > most and rate < can_serve, "oom": rate > can_serve}[name]


def test_the_files_the_guide_names_exist():
    named = re.findall(r"`((?:cluster|playground)/[\w./-]+|[\w-]+\.(?:py|yaml|sh))`", GUIDE)
    assert named
    for name in named:
        assert any((base / name).exists() for base in (DEMO, PLAYGROUND, DEMO / "cluster")), name
    for name in re.findall(r"`((?:core|web)/[\w./-]+)`", GUIDE):
        assert (DEMO.parent / "healthconsole" / name).exists(), name
