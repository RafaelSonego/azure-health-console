"""How a container app or job is set up, in words: ingress, revisions, each container's image, size and probes, and
how it signs in to its registry. Never environment variables or secrets: a registry's password is named, not read."""
from ..model import WARNING
from .details_parts import fact

MODES = {"single": "one at a time: each change replaces the running revision",
         "multiple": "side by side: revisions split traffic as set", "labels": "side by side, each reached by its label"}


def setup(props, job=False):
    """The How it's set up section of an app (`job` False) or a job."""
    config, template = props.get("configuration") or {}, props.get("template") or {}
    facts = [] if job else [_ingress(config.get("ingress"))] + _ip_rules(config.get("ingress"))
    if not job and config.get("activeRevisionsMode"):
        facts.append(fact("Revisions", MODES.get(config["activeRevisionsMode"].lower(), config["activeRevisionsMode"])))
    for c in template.get("containers") or []:
        facts.append(fact(f"Container {c.get('name')}", _container(c, job or not config.get("ingress"))))
    facts += [fact("Registry", _registry(r)) for r in config.get("registries") or []] or \
        [fact("Registry", "none set: its images are pulled without signing in (a public registry)")]
    if (config.get("dapr") or {}).get("enabled"):
        facts.append(fact("Dapr", f"on, as {config['dapr'].get('appId') or 'its own name'}"))
    insecure = [f for f in facts if f.get("status")]
    return {"title": "How it's set up", "facts": insecure + [f for f in facts if not f.get("status")], "note": (
        "From its settings. Without probes of its own, an app with ingress gets Azure's default checks, which only see "
        "the port open. Plain HTTP accepted is yellow, as how it's set up. Environment variables and secrets aren't "
        "read.")}


def _ingress(ingress):
    if not ingress:
        return fact("Ingress", "none: nothing calls it over HTTP (a worker or a queue reader)")
    where = "public (from the internet)" if ingress.get("external") else "only from inside its environment"
    port = ingress.get("exposedPort") if ingress.get("transport") == "tcp" else ingress.get("targetPort")
    over = f" over {ingress['transport'].upper()}" if ingress.get("transport") not in (None, "auto", "http") else ""
    text = f"{where}, to port {port}{over}"
    if ingress.get("allowInsecure"):
        return fact("Ingress", f"{text}; plain HTTP is accepted too", WARNING, setting=True)
    return fact("Ingress", text)


def _ip_rules(ingress):
    rules = (ingress or {}).get("ipSecurityRestrictions") or []
    if not rules:
        return []
    allows = sum(1 for r in rules if (r.get("action") or "").lower() == "allow")
    return [fact("Address rules", f"{len(rules)}: {allows} allow, {len(rules) - allows} deny"
                 + ("; any address not allowed is refused" if allows else ""))]


def _container(c, no_ingress):
    size = c.get("resources") or {}
    probes = sorted((p.get("type") or "").lower() for p in c.get("probes") or [] if p.get("type"))
    checks = (f"probes: {', '.join(probes)}" if probes else "no probes: Azure restarts it only when it exits"
              if no_ingress else "no probes of its own: Azure's default checks see only the port open")
    return f"{c.get('image') or 'no image'}; {size.get('cpu') or '?'} CPU, {size.get('memory') or '?'}; {checks}"


def _registry(registry):
    how = ("with a managed identity" if registry.get("identity") else
           "with a user name and a password kept as a secret" if registry.get("passwordSecretRef") else "without signing in")
    return f"{registry.get('server') or '?'}, {how}"
