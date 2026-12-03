"""Read-only checks: no CLI startup, network request, auth lookup, or repair."""

import json
import os
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agents/codex"))
from homes import codex_homes
import package_store as packages


def codex_enabled_plugins(path):
    if not path.exists():
        return set()
    text = path.read_text()
    try:
        import tomllib
    except ImportError:
        # Older system Pythons can read the explicit plugin tables written by Codex; unrecognized layouts remain unverified.
        pattern = r"(?m)^\[plugins\.(['\"])([^'\"]+)\1\]\s*\n(.*?)(?=^\[|\Z)"
        return {match.group(2) for match in re.finditer(pattern, text, flags=re.DOTALL)
                if re.search(r"(?m)^enabled\s*=\s*true\s*(?:#.*)?$", match.group(3))}
    return {name for name, settings in tomllib.loads(text).get("plugins", {}).items() if isinstance(settings, dict) and settings.get("enabled")}


def codex_disabled_skill_paths(path):
    try:
        import tomllib
    except ImportError:
        return None
    if not path.exists():
        return set()
    rules = tomllib.loads(path.read_text()).get("skills", {}).get("config", [])
    return {rule["path"] for rule in rules if isinstance(rule, dict) and rule.get("path") and not rule.get("enabled", True)}


def read_json_object(path, label):
    data = json.loads(path.read_text())
    if not isinstance(data, dict):
        raise ValueError(label + " must be a JSON object")
    return data


def doctor(catalog, root, as_json=False):
    checks = []

    def record(label, status, detail):
        checks.append({"check": label, "status": status, "detail": detail})

    try:
        receipt = packages.verify_release(catalog)
        record("shared packages", "ok", "Pinned source checksums and authored files match")
    except (OSError, ValueError, KeyError) as error:
        receipt = None
        record("shared packages", "fail", str(error))

    def link(label, path, target):
        good = path.is_symlink() and path.exists() and path.resolve() == target.resolve()
        record(label, "ok" if good else "fail", str(path))

    link("marketplace", packages.store_root() / "marketplace", packages.release_path(catalog))
    for skill in sorted((root / "agents/skills").iterdir()):
        if (skill / "SKILL.md").is_file():
            for host in (".agents", ".claude", ".gemini/config"):
                link(host + " " + skill.name, Path.home() / host / "skills" / skill.name, skill)

    exported_targets = {(host, skill) for _, skill, host in packages.exported_skill_targets(catalog)}
    releases_root = (packages.store_root() / "releases").resolve()
    for plugin in catalog["plugins"]:
        package = packages.package_path(catalog, plugin)
        for skill in plugin["skills"]:
            duplicates = []
            for _, host in packages.SKILL_HOSTS:
                dest = Path.home() / host / "skills" / skill
                if (host, skill) in exported_targets:
                    link(host + " " + skill, dest, package / "skills" / skill)
                elif dest.is_symlink() and releases_root in dest.resolve().parents:
                    duplicates.append(str(dest))
            record("no duplicate export " + skill, "fail" if duplicates else "ok",
                   "Stale exported skill link duplicates native plugins: " + ", ".join(duplicates) if duplicates else "No duplicated exported skill links")
        if plugin.get("root_link"):
            link(plugin["id"] + " root", Path.home() / plugin["root_link"], package)
        if plugin.get("mcp"):
            try:
                mcp = read_json_object(package / ".mcp.json", plugin["id"] + " .mcp.json")
                if not mcp:
                    raise ValueError("empty MCP definition")
                record(plugin["id"] + " MCP", "ok", "Configuration present; account authorization is not checked")
            except (OSError, ValueError) as error:
                record(plugin["id"] + " MCP", "fail", str(error))

    settings_path = Path.home() / ".claude/settings.json"
    registry_path = Path.home() / ".claude/plugins/installed_plugins.json"
    try:
        settings = read_json_object(settings_path, str(settings_path))
        registry = read_json_object(registry_path, str(registry_path)).get("plugins", {})
        if not isinstance(registry, dict):
            raise ValueError("Claude plugin registry plugins entry must be an object")
        enabled_map = settings.get("enabledPlugins", {})
        if not isinstance(enabled_map, dict):
            raise ValueError("Claude enabledPlugins must be an object")
        managed = {p[key] for p in catalog["plugins"] for key in ("id", "legacy_id")}
        extra = {name for name, enabled in enabled_map.items() if enabled and name not in managed}
        if extra:
            record("unmanaged Claude plugins", "warn", "Outside the shared catalog: " + ", ".join(sorted(extra)))
        supported = {p["id"] for p in catalog["plugins"] if p["claude"]}
        active = {name for name, enabled in enabled_map.items() if enabled}
        active.update(name for name, rows in registry.items() if isinstance(rows, list) and any(isinstance(row, dict) and row.get("scope") == "user" for row in rows))
        retired = {name for name in active if name.endswith("@" + catalog["marketplace"]) and name not in supported}
        record("claude catalog membership", "fail" if retired else "ok", "Retired or unsupported plugins: " + ", ".join(sorted(retired)) if retired else "Only supported catalog plugins installed")
        for plugin in catalog["plugins"]:
            if not plugin["claude"]:
                continue
            expected = packages.plugin_version(catalog, plugin)
            rows = registry.get(plugin["id"], [])
            row = next((r for r in rows if isinstance(r, dict) and r.get("scope") == "user" and r.get("version") == expected), None) if isinstance(rows, list) else None
            enabled = enabled_map.get(plugin["id"]) is True
            good = enabled and bool(row) and packages.cache_matches_receipt(Path(row.get("installPath", "")), plugin["id"].split("@")[0], receipt)
            record("claude " + plugin["id"], "ok" if good else "fail", "Expected " + expected)
    except (OSError, ValueError) as error:
        record("claude plugins", "fail", str(error))

    for home in codex_homes():
        hidden = codex_disabled_skill_paths(home / "config.toml")
        if hidden is None:
            record(str(home) + " exported skill copies", "warn", "Python 3.11 or later is needed to read skill rules from config.toml")
        else:
            stale_rules = sorted(path for path in hidden if releases_root in Path(path).parents)
            visible = [path for path in packages.exported_skill_documents(catalog) if path not in hidden]
            problems = (["Codex lists these plugin skills twice: " + ", ".join(visible)] if visible else []) + (
                ["Stale release skill rules in config.toml: " + ", ".join(stale_rules)] if stale_rules and not visible else []
            )
            record(str(home) + " exported skill copies", "fail" if problems else "ok",
                   "; ".join(problems) if problems else "No duplicated or stale exported plugin skill rules")
        enabled_plugins = codex_enabled_plugins(home / "config.toml")
        supported = {p["id"] for p in catalog["plugins"] if p["codex"]}
        retired = {name for name in enabled_plugins if name.endswith("@" + catalog["marketplace"]) and name not in supported}
        record(str(home) + " catalog membership", "fail" if retired else "ok", "Retired or unsupported plugins: " + ", ".join(sorted(retired)) if retired else "Only supported catalog plugins enabled")
        unwanted = sorted(enabled_plugins & set(catalog.get("codex_disabled_plugins", [])))
        record(str(home) + " disabled plugins", "fail" if unwanted else "ok", "Turned off in the catalog but enabled: " + ", ".join(unwanted) if unwanted else "Catalog-disabled plugins are off")
        for plugin in catalog["plugins"]:
            if not plugin["codex"]:
                continue
            name = plugin["id"].split("@")[0]
            version = packages.plugin_version(catalog, plugin)
            cache = home / "plugins/cache" / catalog["marketplace"] / name / version
            enabled = plugin["id"] in enabled_plugins
            good = enabled and packages.cache_matches_receipt(cache, name, receipt)
            record(str(home) + " " + name, "ok" if good else "fail", "Expected " + version)

    agy_config_dir = Path.home() / ".gemini/config"
    agy_plugins_dir = agy_config_dir / "plugins"
    try:
        agy_config_path = agy_config_dir / "config.json"
        agy_config = read_json_object(agy_config_path, str(agy_config_path)) if agy_config_path.is_file() else {}
        agy_plugin_prefs = agy_config.get("plugins", {})
        if not isinstance(agy_plugin_prefs, dict):
            raise ValueError("agy config.json plugins must be an object")
        marker = "+" + catalog["marketplace"] + "."
        supported_agy = {p["id"].split("@")[0] for p in catalog["plugins"] if p["agy"]}
        retired_agy = []
        if agy_plugins_dir.is_dir():
            for entry in sorted(agy_plugins_dir.iterdir()):
                manifest_path = entry / "plugin.json"
                if not entry.is_dir() or not manifest_path.is_file():
                    continue
                try:
                    manifest = read_json_object(manifest_path, str(manifest_path))
                except (OSError, ValueError):
                    continue
                if marker in str(manifest.get("version", "")) and entry.name not in supported_agy:
                    retired_agy.append(entry.name)
        record("agy catalog membership", "fail" if retired_agy else "ok",
               "Retired or unsupported plugins: " + ", ".join(retired_agy) if retired_agy else "Only supported catalog plugins installed")
        for plugin in catalog["plugins"]:
            if not plugin["agy"]:
                continue
            name = plugin["id"].split("@")[0]
            expected = packages.plugin_version(catalog, plugin)
            installed_dir = agy_plugins_dir / name
            manifest_path = installed_dir / "plugin.json"
            good = False
            if manifest_path.is_file():
                try:
                    manifest = read_json_object(manifest_path, str(manifest_path))
                except (OSError, ValueError):
                    manifest = {}
                pref = agy_plugin_prefs.get(name, {}) if isinstance(agy_plugin_prefs, dict) else {}
                enabled = pref.get("enabled") if isinstance(pref, dict) and "enabled" in pref else not manifest.get("disabled", False)
                mcp_ok = True
                if plugin.get("mcp"):
                    try:
                        mcp = read_json_object(installed_dir / "mcp_config.json", str(installed_dir / "mcp_config.json"))
                        mcp_ok = bool(mcp.get("mcpServers"))
                    except (OSError, ValueError):
                        mcp_ok = False
                skills_ok = packages.cache_matches_receipt(installed_dir, name, receipt, skills_only=True, skills=plugin["skills"])
                good = manifest.get("version") == expected and bool(enabled) and mcp_ok and skills_ok
            record("agy " + name, "ok" if good else "fail", "Expected " + expected)
    except (OSError, ValueError) as error:
        record("agy plugins", "fail", str(error))

    for tool in ("claude", "codex", "agy", "node", "pnpm"):
        fallback = Path.home() / ".local/bin" / tool
        found = shutil.which(tool) or (str(fallback) if fallback.is_file() and os.access(fallback, os.X_OK) else None)
        record("dependency " + tool, "ok" if found else "warn", found or "Not installed or not on PATH")
    record("runtime limits", "info", "OAuth grants and browser/model execution are not tested by this read-only check.")
    report = {"healthy": not any(c["status"] == "fail" for c in checks), "checks": checks}
    if as_json:
        print(json.dumps(report, indent=2))
    else:
        for check in checks:
            if check["status"] != "ok":
                print("[" + check["status"].upper() + "] " + check["check"] + ": " + check["detail"])
        print("Health check: " + str(sum(c["status"] == "ok" for c in checks)) + " passed, " +
              str(sum(c["status"] == "fail" for c in checks)) + " failed, " +
              str(sum(c["status"] == "warn" for c in checks)) + " warnings")
    return report["healthy"]
