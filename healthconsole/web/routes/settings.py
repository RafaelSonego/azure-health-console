"""Settings: its routes, registered on the console's blueprint by `create_blueprint`."""
from operator import attrgetter

from flask import g, jsonify, request

from ...core import config, profiles, settings_file


def register(blueprint, shared):
    (apply_settings, client, config_file, scope_payload, settings, tenant_of) = attrgetter(
        "apply_settings", "client", "config_file", "scope_payload", "settings", "tenant_of")(shared)

    def settings_payload(arm_client):
        tenant, _ = tenant_of(arm_client)
        keys = config.entry_keys(settings, tenant, wildcard=True)
        fields = []
        for section, key, kind, help_text in config.SCHEMA:
            default = config.DEFAULTS[section][key] if section else config.DEFAULTS[key]
            value = settings[section][key] if section else settings[key]
            fields.append({"name": f"{section}.{key}" if section else key, "section": section or "files",
                           "type": list(kind) if isinstance(kind, tuple) else kind,
                           "help": help_text, "default": default, "value": value})
        return {
            "path": str(config_file), "exists": config_file.is_file(), "fields": fields,
            "tenant": {"key_used": keys[0] if keys else None,
                       "suggested_key": tenant.get("domain") or tenant.get("id"),
                       "name": tenant.get("name") or tenant.get("id")},
            **scope_payload(tenant),
            "kubeconfig_paths": settings["aks"]["kubeconfig_paths"],
        }

    @blueprint.get("/api/settings")
    def settings_view():
        return jsonify(settings_payload(client()))

    @blueprint.post("/api/settings")
    def settings_save():
        body = request.get_json(silent=True) or {}
        g.audit_detail = {"changed": sorted(body["values"]) if isinstance(body.get("values"), dict) else []}
        try:
            new = settings_file.apply(config_file, values=body.get("values"))
        except config.ConfigError as error:
            return jsonify(error=str(error), kind="config"), 400
        try:
            apply_settings(new)
        except (OSError, profiles.ProfileError) as error:  # e.g. a log or profile folder another account can change
            return jsonify(error=f"Saved, but not all of it is in use: {error}", kind="config"), 400
        return jsonify(saved=True, backup=str(config_file) + ".bak", settings=settings_payload(client()))

    @blueprint.post("/api/settings/reload")
    def settings_reload():
        try:
            new = config.load(config_file)
        except config.ConfigError as error:
            return jsonify(error=str(error), kind="config"), 400
        try:
            apply_settings(new)
        except (OSError, profiles.ProfileError) as error:
            return jsonify(error=f"Reloaded, but not all of it is in use: {error}", kind="config"), 400
        return jsonify(settings_payload(client()))
