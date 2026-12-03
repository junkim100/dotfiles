"""Pinned upstream packages in a neutral store, independent of agent caches."""

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
import urllib.request


# Bump when finish_release writes a different layout, so machines build a new release instead of reusing one that lacks the new files. 2 adds the Codex-native marketplace; 3 leaves out omit_skills; 4 normalizes manifest names and supports mcp_only and strip_mcp_headers.
RELEASE_FORMAT = 4


def digest(catalog):
    return hashlib.sha256((str(RELEASE_FORMAT) + json.dumps(catalog, sort_keys=True)).encode()).hexdigest()[:16]


def store_root():
    return Path.home() / ".local/share/agent-plugins"


def release_path(catalog):
    return store_root() / "releases" / digest(catalog)


def plugin_version(catalog, plugin):
    return plugin["version"] + "+dotfiles." + digest(catalog)


def package_path(catalog, plugin):
    return release_path(catalog) / "plugins" / plugin["id"].split("@")[0]


SKILL_HOSTS = (("claude", ".claude"), ("codex", ".agents"), ("agy", ".gemini/config"))


def exported_skill_targets(catalog):
    # Export a plugin's skills only into clients that do not install that plugin natively, avoiding duplicate skill listings.
    targets = []
    for plugin in catalog["plugins"]:
        for client, host in SKILL_HOSTS:
            if not plugin[client]:
                for skill in plugin["skills"]:
                    targets.append((plugin, skill, host))
    return targets


def exported_skill_documents(catalog):
    # Canonical SKILL.md paths of plugin skills exported into ~/.agents/skills for plugins that Codex also installs natively.
    return sorted(
        str((package_path(catalog, plugin) / "skills" / skill / "SKILL.md").resolve())
        for plugin, skill, host in exported_skill_targets(catalog)
        if host == ".agents" and plugin["codex"]
    )


def file_hash(path):
    hasher = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(block)
    return hasher.hexdigest()


def cache_matches_receipt(cache, name, receipt, skills_only=False, skills=None):
    if not cache.is_dir() or not receipt:
        return False
    plugin_prefix = "plugins/" + name + "/"
    if skills_only:
        prefixes = [plugin_prefix + "skills/" + skill + "/" for skill in (skills or [])]
        for relative, expected in receipt["files"].items():
            if any(relative.startswith(prefix) for prefix in prefixes):
                path = cache / relative[len(plugin_prefix):]
                if not path.is_file() or file_hash(path) != expected:
                    return False
        return True
    for relative, expected in receipt["files"].items():
        if relative.startswith(plugin_prefix):
            path = cache / relative[len(plugin_prefix):]
            if not path.is_file() or file_hash(path) != expected:
                return False
    return True


def download(source, destination):
    url = "https://codeload.github.com/" + source["repo"] + "/tar.gz/" + source["revision"]
    print("[FETCH] " + source["repo"] + " at " + source["revision"], flush=True)
    with urllib.request.urlopen(url, timeout=120) as response, destination.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    if file_hash(destination) != source["sha256"]:
        raise ValueError("Archive checksum mismatch for " + source["repo"])


def unpack_package(archive, subdirectory, destination):
    # Only regular files and directories from the selected upstream subtree are accepted; archive symlinks, hard links, and path traversal are rejected.
    count = 0
    with tarfile.open(archive) as bundle:
        members = bundle.getmembers()
        if not members:
            raise ValueError("Upstream archive is empty: " + str(archive))
        top = PurePosixPath(members[0].name).parts[0]
        prefix = PurePosixPath(top) / subdirectory
        for member in members:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Unsafe archive path: " + member.name)
            try:
                relative = path.relative_to(prefix)
            except ValueError:
                continue
            target = destination.joinpath(*relative.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                with bundle.extractfile(member) as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                target.chmod(member.mode & 0o777)
                count += 1
            else:
                raise ValueError("Unsupported archive entry: " + member.name)
    if not count:
        raise ValueError("Upstream package directory is empty: " + subdirectory)


def strip_mcp_headers(mcp_path):
    raw = json.loads(mcp_path.read_text())
    if not isinstance(raw, dict) or not raw:
        raise ValueError("Invalid MCP configuration: " + str(mcp_path))
    servers = raw["mcpServers"] if isinstance(raw.get("mcpServers"), dict) else raw
    cleaned = {}
    for server_name, config in servers.items():
        if isinstance(config, dict):
            cleaned[server_name] = {k: v for k, v in config.items() if k != "headers"}
        else:
            cleaned[server_name] = config
    mcp_path.write_text(json.dumps({"mcpServers": cleaned}, indent=2) + "\n")


def finish_release(catalog, directory):
    entries, codex_entries = [], []
    for plugin in catalog["plugins"]:
        name = plugin["id"].split("@")[0]
        package = directory / "plugins" / name
        manifest_path = package / ".claude-plugin/plugin.json"
        manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"name": name}
        manifest["name"] = name
        manifest["version"] = plugin_version(catalog, plugin)
        if plugin.get("mcp_only"):
            for component in ("skills", "commands"):
                component_dir = package / component
                if component_dir.exists():
                    shutil.rmtree(component_dir)
                manifest.pop(component, None)
        if plugin.get("lspServers"):
            manifest["lspServers"] = plugin["lspServers"]
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, indent=2) + "\n")
        # Native manifests take precedence over Claude's compatibility manifest, so keep every manifest on the same normalized name and pinned version.
        for relative in ("plugin.json", ".codex-plugin/plugin.json"):
            path = package / relative
            if path.is_file():
                native = json.loads(path.read_text())
                native["name"] = name
                native["version"] = manifest["version"]
                if plugin.get("mcp_only"):
                    native.pop("skills", None)
                    native.pop("commands", None)
                path.write_text(json.dumps(native, indent=2) + "\n")
        for skill in plugin["skills"]:
            if not (package / "skills" / skill / "SKILL.md").is_file():
                raise ValueError("Upstream skill is missing: " + name + "/" + skill)
        # Skills the catalog turns off leave the release entirely, so no client's native plugin lists them.
        for skill in plugin.get("omit_skills", []):
            if not (package / "skills" / skill / "SKILL.md").is_file():
                raise ValueError("Omitted upstream skill is missing: " + name + "/" + skill)
            shutil.rmtree(package / "skills" / skill)
        if plugin.get("mcp"):
            mcp_path = package / ".mcp.json"
            if not mcp_path.is_file():
                raise ValueError("Upstream MCP configuration is missing: " + name)
            if plugin.get("strip_mcp_headers"):
                strip_mcp_headers(mcp_path)
        entries.append({"name": name, "source": "./plugins/" + name,
                        "version": manifest["version"], "description": manifest.get("description", name)})
        if plugin.get("codex"):
            codex_entries.append({"name": name, "source": {"source": "local", "path": "./plugins/" + name},
                                  "version": manifest["version"], "description": manifest.get("description", name)})
    marketplace = directory / ".claude-plugin/marketplace.json"
    marketplace.parent.mkdir(parents=True, exist_ok=True)
    marketplace.write_text(json.dumps({"name": catalog["marketplace"], "owner": {"name": "dotfiles"},
                                      "plugins": entries}, indent=2) + "\n")
    # Codex reads its own marketplace file before Claude's, which it accepts only as a compatibility fallback. List only the plugins the catalog supports there.
    codex_marketplace = directory / ".agents/plugins/marketplace.json"
    codex_marketplace.parent.mkdir(parents=True, exist_ok=True)
    codex_marketplace.write_text(json.dumps({"name": catalog["marketplace"], "interface": {"displayName": "Dotfiles"},
                                            "plugins": codex_entries}, indent=2) + "\n")
    files = {str(p.relative_to(directory)): file_hash(p) for p in directory.rglob("*") if p.is_file()}
    (directory / "receipt.json").write_text(json.dumps({"catalog": catalog, "files": files}, indent=2) + "\n")


def verify_release(catalog):
    directory = release_path(catalog)
    receipt = json.loads((directory / "receipt.json").read_text())
    if receipt["catalog"] != catalog:
        raise ValueError("Shared package receipt does not match the catalog")
    for relative, expected in receipt["files"].items():
        path = directory / relative
        if not path.is_file() or file_hash(path) != expected:
            raise ValueError("Shared package file is missing or modified: " + str(path))
    return receipt


def prepare(catalog):
    destination = release_path(catalog)
    if destination.exists():
        verify_release(catalog)
        print("[SKIP] Verified pinned shared packages: " + str(destination), flush=True)
        return
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=str(destination.parent)) as scratch:
        scratch = Path(scratch)
        output = scratch / "release"
        archives = {}
        for key, source in catalog["sources"].items():
            archive = store_root() / "archives" / (source["sha256"] + ".tgz")
            if archive.is_file():
                if file_hash(archive) != source["sha256"]:
                    raise ValueError("Cached archive checksum mismatch: " + str(archive))
            else:
                archive.parent.mkdir(parents=True, exist_ok=True)
                fetched = scratch / (key + ".tgz")
                download(source, fetched)
                os.replace(fetched, archive)
            archives[key] = archive
        for plugin in catalog["plugins"]:
            name = plugin["id"].split("@")[0]
            unpack_package(archives[plugin["source"]], plugin["path"], output / "plugins" / name)
        finish_release(catalog, output)
        # Publish only complete releases so a failed download or validation leaves the previous release and live links untouched.
        os.rename(output, destination)
    verify_release(catalog)
    print("[OK] Prepared pinned shared packages: " + str(destination), flush=True)
