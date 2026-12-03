#!/usr/bin/env python3
"""Reconcile the shared catalog through native CLIs; never edit auth or caches."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "agents/codex"))
import package_store as packages
from health import doctor
from rpc import CodexAppServer

CATALOG = Path(__file__).with_name("catalog.json")


def read_catalog():
    catalog = json.loads(CATALOG.read_text())
    seen = set()
    skills = set()
    for source in catalog["sources"].values():
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", source["repo"]):
            raise ValueError("Invalid upstream repository")
        if not re.fullmatch(r"[a-f0-9]{40}", source["revision"]) or not re.fullmatch(r"[a-f0-9]{64}", source["sha256"]):
            raise ValueError("Every source needs a full commit and archive checksum")
    for plugin in catalog["plugins"]:
        name, marketplace = plugin["id"].split("@")
        if not re.fullmatch(r"[a-z0-9-]+", name) or marketplace != catalog["marketplace"] or plugin["id"] in seen:
            raise ValueError("Invalid or duplicate plugin: " + plugin["id"])
        if plugin["source"] not in catalog["sources"] or Path(plugin["path"]).is_absolute() or ".." in Path(plugin["path"]).parts:
            raise ValueError("Invalid source path for " + name)
        seen.add(plugin["id"])
        for agent in ("claude", "codex", "agy"):
            if not isinstance(plugin[agent], bool):
                raise ValueError("Each plugin must declare support for " + agent)
        if not plugin.get("limitations"):
            raise ValueError("Each plugin must describe its portability: " + name)
        if plugin.get("mcp_only") and (plugin["skills"] or plugin.get("omit_skills")):
            raise ValueError("mcp_only plugin cannot also declare skills or omit_skills: " + name)
        for skill in plugin["skills"] + plugin.get("omit_skills", []):
            if skill in skills or not re.fullmatch(r"[a-z0-9-]+", skill):
                raise ValueError("Duplicate or unsafe skill: " + skill)
            skills.add(skill)
    for plugin_id in catalog.get("codex_disabled_plugins", []):
        if not re.fullmatch(r"[a-z0-9-]+@[a-z0-9-]+", plugin_id) or plugin_id.endswith("@" + catalog["marketplace"]):
            raise ValueError("codex_disabled_plugins lists only plugins from other marketplaces: " + plugin_id)
    return catalog


def call(args, env=None, json_output=False):
    result = subprocess.run(args, env=env, check=True, text=True,
                            stdout=subprocess.PIPE if json_output else None, timeout=600)
    return json.loads(result.stdout) if json_output else None


def binary(name):
    path = shutil.which(name)
    fallback = Path.home() / ".local/bin" / name
    if path:
        return path
    if fallback.is_file() and os.access(fallback, os.X_OK):
        return str(fallback)
    raise ValueError(name + " is missing; run agents/install.sh first")


def ensure_claude_marketplace(cli, catalog, env):
    source = packages.store_root() / "marketplace"
    registry = Path.home() / ".claude/plugins/known_marketplaces.json"
    data = json.loads(registry.read_text()) if registry.exists() else {}
    found = data.get(catalog["marketplace"]) if isinstance(data, dict) else None
    actual = (found.get("source") or {}).get("path", "") if isinstance(found, dict) else ""
    if found:
        if not actual or Path(actual).resolve() != source.resolve():
            raise ValueError("Marketplace " + catalog["marketplace"] + " points elsewhere; inspect it before changing it")
        print("[SKIP] claude shared marketplace", flush=True)
    else:
        call([cli, "plugin", "marketplace", "add", str(source)], env)


def ensure_codex_marketplace(cli, catalog, codex_home, env):
    source = packages.store_root() / "marketplace"
    key_path = "marketplaces." + catalog["marketplace"] + ".source"
    with CodexAppServer(codex_home, cli=cli, env=env) as server:
        config = server.request("config/read", {"includeLayers": False}).get("config") or {}
        found = (config.get("marketplaces") or {}).get(catalog["marketplace"])
        actual = found.get("source", "") if isinstance(found, dict) else ""
        if found:
            if not actual or Path(actual).resolve() != source.resolve():
                previous = Path(actual).resolve() if actual else None
                managed = previous and previous.parent == (packages.store_root() / "releases").resolve() and (previous / "receipt.json").is_file()
                if managed:
                    print("[UPDATE] Codex marketplace to the selected pinned release", flush=True)
                    server.request("config/value/write", {"keyPath": key_path, "value": str(source), "mergeStrategy": "upsert"})
                    return
                raise ValueError("Marketplace " + catalog["marketplace"] + " points elsewhere; inspect it before changing it")
            print("[SKIP] codex shared marketplace", flush=True)
            return
    call([cli, "plugin", "marketplace", "add", str(source)], env)
    # The CLI canonicalizes symlinks on add; persist the stable pointer so selecting a new release never requires removing a marketplace.
    with CodexAppServer(codex_home, cli=cli, env=env) as server:
        server.request("config/value/write", {"keyPath": key_path, "value": str(source), "mergeStrategy": "upsert"})


def installed(agent, cli, catalog, env):
    args = [cli, "plugin", "list"]
    if agent == "codex":
        args += ["--marketplace", catalog["marketplace"]]
    data = call(args + ["--json"], env, True)
    if agent == "agy":
        if data is None:
            data = []
        if not isinstance(data, list):
            raise ValueError("agy returned an unexpected plugin list")
        return {row["name"]: row for row in data if row.get("name")}
    if agent == "claude":
        if not isinstance(data, list):
            raise ValueError("Claude returned an unexpected plugin list")
        return {row["id"]: row for row in data if row.get("scope") == "user"}
    if not isinstance(data, dict) or not isinstance(data.get("installed"), list):
        raise ValueError("Codex returned an unexpected plugin list")
    return {row["pluginId"]: row for row in data["installed"] if row.get("installed")}


def reconcile_claude(catalog):
    cli = binary("claude")
    env = dict(os.environ)
    receipt = packages.verify_release(catalog)
    ensure_claude_marketplace(cli, catalog, env)
    rows = installed("claude", cli, catalog, env)
    for plugin in catalog["plugins"]:
        plugin_id = plugin["id"]
        if not plugin["claude"]:
            print("[LIMIT] claude " + plugin_id + ": " + plugin["limitations"], flush=True)
            continue
        name = plugin_id.split("@")[0]
        row = rows.get(plugin_id)
        version = packages.plugin_version(catalog, plugin)
        cache = Path.home() / ".claude/plugins/cache" / catalog["marketplace"] / name / version
        cache_ok = packages.cache_matches_receipt(cache, name, receipt)
        if not row or row.get("version") != version or not cache_ok:
            if row and not cache_ok and cache.exists():
                shutil.rmtree(cache)
            action = "update" if row else "install"
            call([cli, "plugin", action, plugin_id, "--scope", "user"], env)
            row = installed("claude", cli, catalog, env).get(plugin_id, {})
        elif row.get("enabled"):
            print("[SKIP] claude " + plugin_id + " " + version, flush=True)
            continue
        if not row.get("enabled"):
            call([cli, "plugin", "enable", plugin_id, "--scope", "user"], env)
    rows = installed("claude", cli, catalog, env)
    for plugin in catalog["plugins"]:
        row = rows.get(plugin["id"], {})
        if plugin["claude"] and (not row.get("enabled") or row.get("version") != packages.plugin_version(catalog, plugin)):
            raise ValueError("claude does not have the enabled pinned plugin: " + plugin["id"])
    # Retire dotfiles-owned plugins and known former IDs only after supported replacements work.
    supported = {plugin["id"] for plugin in catalog["plugins"] if plugin["claude"]}
    retired = {plugin_id for plugin_id in rows if plugin_id.endswith("@" + catalog["marketplace"]) and plugin_id not in supported}
    for plugin_id in sorted(retired):
        call([cli, "plugin", "uninstall", plugin_id, "--scope", "user", "--keep-data"], env)
    for plugin in catalog["plugins"]:
        legacy = plugin["legacy_id"]
        if rows.get(legacy, {}).get("enabled"):
            call([cli, "plugin", "disable", legacy, "--scope", "user"], env)


def reconcile_codex(catalog, codex_home):
    cli = binary("codex")
    env = dict(os.environ, CODEX_HOME=str(codex_home))
    receipt = packages.verify_release(catalog)
    ensure_codex_marketplace(cli, catalog, codex_home, env)
    rows = installed("codex", cli, catalog, env)
    to_enable = []
    for plugin in catalog["plugins"]:
        plugin_id = plugin["id"]
        if not plugin["codex"]:
            print("[LIMIT] codex " + plugin_id + ": " + plugin["limitations"], flush=True)
            continue
        name = plugin_id.split("@")[0]
        row = rows.get(plugin_id)
        version = packages.plugin_version(catalog, plugin)
        cache = codex_home / "plugins/cache" / catalog["marketplace"] / name / version
        cache_ok = packages.cache_matches_receipt(cache, name, receipt)
        if not row or row.get("version") != version or not cache_ok:
            if not cache_ok and cache.exists():
                shutil.rmtree(cache)
            call([cli, "plugin", "add", plugin_id], env)
            row = installed("codex", cli, catalog, env).get(plugin_id, {})
        elif row.get("enabled"):
            print("[SKIP] codex " + plugin_id + " " + version, flush=True)
            continue
        if row and not row.get("enabled"):
            to_enable.append(plugin_id)

    # Apply all Codex config edits in a single app-server session.
    with CodexAppServer(codex_home, cli=cli, env=env) as server:
        if to_enable:
            edits = [{"keyPath": 'plugins."' + pid + '".enabled', "value": True, "mergeStrategy": "upsert"} for pid in to_enable]
            server.request("config/batchWrite", {"edits": edits})
            for pid in to_enable:
                print("[CONFIG] codex " + pid + " enabled=True", flush=True)

    rows = installed("codex", cli, catalog, env)
    for plugin in catalog["plugins"]:
        row = rows.get(plugin["id"], {})
        if plugin["codex"] and (not row.get("enabled") or row.get("version") != packages.plugin_version(catalog, plugin)):
            raise ValueError("codex does not have the enabled pinned plugin: " + plugin["id"])

    supported = {plugin["id"] for plugin in catalog["plugins"] if plugin["codex"]}
    retired = {plugin_id for plugin_id in rows if plugin_id.endswith("@" + catalog["marketplace"]) and plugin_id not in supported}
    for plugin_id in sorted(retired):
        call([cli, "plugin", "remove", plugin_id], env)

    with CodexAppServer(codex_home, cli=cli, env=env) as server:
        config = server.request("config/read", {"includeLayers": False}).get("config") or {}
        plugins_cfg = config.get("plugins") or {}
        edits = []
        disabled_log = []
        for plugin_id, settings in plugins_cfg.items():
            if plugin_id.endswith("@" + catalog["marketplace"]) and plugin_id not in supported | retired and (settings or {}).get("enabled"):
                edits.append({"keyPath": 'plugins."' + plugin_id + '".enabled', "value": False, "mergeStrategy": "upsert"})
                disabled_log.append(plugin_id)
        for plugin in catalog["plugins"]:
            legacy = plugin["legacy_id"]
            if (plugins_cfg.get(legacy) or {}).get("enabled"):
                edits.append({"keyPath": 'plugins."' + legacy + '".enabled', "value": False, "mergeStrategy": "upsert"})
                disabled_log.append(legacy)
        for plugin_id in catalog.get("codex_disabled_plugins", []):
            if (plugins_cfg.get(plugin_id) or {}).get("enabled") is not False:
                edits.append({"keyPath": 'plugins."' + plugin_id + '".enabled', "value": False, "mergeStrategy": "upsert"})
                disabled_log.append(plugin_id)
        releases = (packages.store_root() / "releases").resolve()
        rules = (config.get("skills") or {}).get("config") or []
        kept = [rule for rule in rules if not (rule.get("path") and releases in Path(rule["path"]).parents)]
        wanted = kept + [{"path": path, "enabled": False} for path in packages.exported_skill_documents(catalog)]
        skills_changed = wanted != rules
        if skills_changed:
            edits.append({"keyPath": "skills.config", "value": wanted, "mergeStrategy": "replace"})
        if edits:
            server.request("config/batchWrite", {"edits": edits})
            for pid in disabled_log:
                print("[CONFIG] codex " + pid + " enabled=False", flush=True)
            if skills_changed:
                print("[CONFIG] codex hides " + str(len(wanted) - len(kept)) + " exported plugin skill copies", flush=True)
        elif not skills_changed:
            print("[SKIP] codex exported plugin skill rules are already up to date", flush=True)


def reconcile_agy(catalog):
    cli = binary("agy")
    env = dict(os.environ)
    receipt = packages.verify_release(catalog)
    rows = installed("agy", cli, catalog, env)
    marker = "+" + catalog["marketplace"] + "."
    for plugin in catalog["plugins"]:
        plugin_id = plugin["id"]
        name = plugin_id.split("@")[0]
        if not plugin["agy"]:
            print("[LIMIT] agy " + plugin_id + ": " + plugin["limitations"], flush=True)
            continue
        row = rows.get(name)
        version = packages.plugin_version(catalog, plugin)
        target = Path.home() / ".gemini/config/plugins" / name
        if row and marker not in str(row.get("version", "")):
            raise ValueError("agy plugin " + name + " is not managed by dotfiles; inspect or uninstall it before continuing")
        if not row and target.exists():
            raise ValueError("Refusing to replace unmanaged agy plugin directory: " + str(target))
        has_mcp = (not plugin.get("mcp")) or (target / "mcp_config.json").is_file()
        skills_ok = packages.cache_matches_receipt(target, name, receipt, skills_only=True, skills=plugin["skills"]) if target.is_dir() else False
        if not row or row.get("version") != version or not target.is_dir() or not has_mcp or not skills_ok:
            call([cli, "plugin", "install", str(packages.package_path(catalog, plugin))], env)
            row = installed("agy", cli, catalog, env).get(name, {})
        elif row.get("enabled"):
            print("[SKIP] agy " + plugin_id + " " + version, flush=True)
            continue
        if not row.get("enabled"):
            call([cli, "plugin", "enable", name], env)
    rows = installed("agy", cli, catalog, env)
    for plugin in catalog["plugins"]:
        name = plugin["id"].split("@")[0]
        row = rows.get(name, {})
        if plugin["agy"] and (not row.get("enabled") or row.get("version") != packages.plugin_version(catalog, plugin)):
            raise ValueError("agy does not have the enabled pinned plugin: " + plugin["id"])
    # Retire dotfiles-owned agy plugins only after supported replacements work. Unmanaged plugins without the dotfiles version marker stay untouched.
    supported = {plugin["id"].split("@")[0] for plugin in catalog["plugins"] if plugin["agy"]}
    retired = {name for name, row in rows.items() if marker in str(row.get("version", "")) and name not in supported}
    for name in sorted(retired):
        call([cli, "plugin", "uninstall", name], env)


def export_skills(catalog):
    packages.verify_release(catalog)
    links = [(packages.release_path(catalog), packages.store_root() / "marketplace", None)]
    for plugin in catalog["plugins"]:
        package = packages.package_path(catalog, plugin)
        if plugin.get("root_link"):
            links.append((package, Path.home() / plugin["root_link"], plugin))
    for plugin, skill, host in packages.exported_skill_targets(catalog):
        package = packages.package_path(catalog, plugin)
        links.append((package / "skills" / skill, Path.home() / host / "skills" / skill, plugin))
    # Preflight all destinations; allow only our releases and previous dotfiles-managed Codex cache links during migration.
    for source, destination, plugin in links:
        if destination.exists() and not destination.is_symlink():
            raise ValueError("Refusing to replace local content: " + str(destination))
        if destination.is_symlink():
            allowed = [packages.store_root() / "releases"]
            if plugin:
                name, marketplace = plugin["legacy_id"].split("@")
                allowed.append(Path.home() / ".codex/plugins/cache" / marketplace / name)
            if not any(root.resolve() in destination.resolve().parents for root in allowed):
                raise ValueError("Refusing to replace an unrelated symlink: " + str(destination))
        call([str(ROOT / "scripts/link-file"), "--dry-run", str(source), str(destination)])
    for source, destination, _ in links:
        call([str(ROOT / "scripts/link-file"), str(source), str(destination)])
    retire_links(catalog)
    print("[INFO] Shared marketplace and portable plugin skill links are up to date.", flush=True)


def retire_links(catalog):
    # Remove exported links created by earlier releases for plugins dropped from the catalog or now installed natively by all clients, touching only symlinks resolving into the release store.
    releases = (packages.store_root() / "releases").resolve()
    current_skills = {(host, skill) for _, skill, host in packages.exported_skill_targets(catalog)}
    current_roots = {plugin["root_link"] for plugin in catalog["plugins"] if plugin.get("root_link")}
    candidates = set()
    for receipt in sorted(releases.glob("*/receipt.json")):
        try:
            plugins = json.loads(receipt.read_text())["catalog"]["plugins"]
        except (OSError, ValueError, KeyError, TypeError):
            continue
        for plugin in plugins:
            for skill in plugin.get("skills", []):
                if re.fullmatch(r"[a-z0-9-]+", skill):
                    for _, host in packages.SKILL_HOSTS:
                        if (host, skill) not in current_skills:
                            candidates.add(Path.home() / host / "skills" / skill)
            root_link = plugin.get("root_link")
            if root_link and root_link not in current_roots and Path(root_link).name == root_link and root_link not in (".", ".."):
                candidates.add(Path.home() / root_link)
    for path in sorted(candidates):
        if path.is_symlink() and releases in path.resolve().parents:
            path.unlink()
            print("[RETIRE] " + str(path), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "dependencies", "claude", "codex", "agy", "export", "check", "doctor"))
    parser.add_argument("--codex-home", type=Path, default=Path.home() / ".codex")
    parser.add_argument("--json", action="store_true", help="Machine-readable doctor report")
    args = parser.parse_args()
    catalog = read_catalog()
    if args.action == "check":
        settings = json.loads((ROOT / "agents/claude-code/settings.json").read_text())
        expected = {p["id"] for p in catalog["plugins"] if p["claude"]}
        actual = {name for name, enabled in settings["enabledPlugins"].items() if enabled}
        managed = expected | {p["legacy_id"] for p in catalog["plugins"]}
        if expected != actual & managed:
            raise ValueError("Claude enabledPlugins and the shared plugin catalog differ: " + str(expected ^ (actual & managed)))
        if actual - managed:
            print("[INFO] Additional machine-local plugins are unmanaged: " + ", ".join(sorted(actual - managed)))
        print("Shared plugin catalog is valid")
    elif args.action == "dependencies":
        binary("node")
        # pnpm 10 supports existing Node 20 installations (pnpm 11 requires Node >=22.13). Reuse newer working commands when present.
        wanted = {"pnpm": "10.34.6"}
        for tool, version in wanted.items():
            try:
                existing = binary(tool)
            except ValueError:
                existing = None
            if existing:
                print("[SKIP] " + tool + " already installed: " + existing)
                continue
            prefix = packages.store_root() / "tools"
            call([binary("npm"), "install", "--prefix", str(prefix), "--no-audit", "--no-fund",
                  "--ignore-scripts", tool + "@" + version])
            for name in ("pnpm", "pnpx"):
                call([str(ROOT / "scripts/link-file"), str(prefix / "node_modules/.bin" / name), str(Path.home() / ".local/bin" / name)])
    elif args.action == "prepare":
        packages.prepare(catalog)
    elif args.action == "export":
        export_skills(catalog)
    elif args.action == "doctor":
        if not doctor(catalog, ROOT, args.json):
            sys.exit(1)
    elif args.action == "agy":
        reconcile_agy(catalog)
    elif args.action == "claude":
        reconcile_claude(catalog)
    else:
        reconcile_codex(catalog, args.codex_home)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        print("Plugin command failed (exit " + str(error.returncode) + ")", file=sys.stderr)
        sys.exit(error.returncode if error.returncode > 0 else 1)
    except (ValueError, KeyError, OSError, RuntimeError, TimeoutError, subprocess.TimeoutExpired) as error:
        print("Plugin setup failed: " + str(error), file=sys.stderr)
        sys.exit(1)
