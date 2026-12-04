#!/usr/bin/env python3
"""Native CLI fixture with real local package copies; no network or model calls."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'agents/plugins'))
import package_store as packages

agent = Path(sys.argv[0]).name
args = sys.argv[1:]
home = Path.home()
codex_home = Path(os.environ.get('CODEX_HOME', str(home / '.codex')))
agy_config_dir = home / '.gemini/config'
catalog = json.loads((ROOT / 'agents/plugins/catalog.json').read_text())
if agent == 'codex':
    state_path = codex_home / 'mock-plugins.json'
elif agent == 'agy':
    state_path = agy_config_dir / 'mock-plugins.json'
else:
    state_path = home / '.claude/mock-plugins.json'
state = json.loads(state_path.read_text()) if state_path.exists() else {'marketplaces': {}, 'plugins': []}


def output(value):
    print(json.dumps(value), flush=True)


def codex_plugin_config():
    return {**state.get('config_only_plugins', {}), **{p['pluginId']: {'enabled': p['enabled']} for p in state['plugins']}}


def agy_list_plugins():
    plugins_dir = agy_config_dir / 'plugins'
    config_path = agy_config_dir / 'config.json'
    config = json.loads(config_path.read_text()) if config_path.is_file() else {}
    prefs = config.get('plugins', {}) if isinstance(config, dict) else {}
    rows = []
    if plugins_dir.is_dir():
        for entry in sorted(plugins_dir.iterdir()):
            manifest_path = entry / 'plugin.json'
            if not entry.is_dir() or not manifest_path.is_file():
                continue
            manifest = json.loads(manifest_path.read_text())
            pref = prefs.get(entry.name, {})
            enabled = pref['enabled'] if 'enabled' in pref else not manifest.get('disabled', False)
            row = {
                'name': entry.name,
                'enabled': bool(enabled),
                'version': manifest.get('version', ''),
                'source': 'claude-code',
                'path': str(entry),
            }
            if (entry / 'skills').is_dir():
                row['skills'] = sorted(p.name for p in (entry / 'skills').iterdir() if (p / 'SKILL.md').is_file())
            if (entry / 'mcp_config.json').is_file():
                mcp = json.loads((entry / 'mcp_config.json').read_text())
                row['mcpServers'] = sorted((mcp.get('mcpServers') or {}).keys())
            rows.append(row)
    return rows


def save():
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state))
    if agent == 'codex':
        text = ''
        for name, source in state['marketplaces'].items():
            text += '[marketplaces.' + name + ']\nsource_type = "local"\nsource = ' + json.dumps(source) + '\n\n'
        for plugin_id, config in codex_plugin_config().items():
            text += '[plugins.' + json.dumps(plugin_id) + ']\nenabled = ' + str(config['enabled']).lower() + '\n\n'
        for rule in state.get('skills_config', []):
            selector = 'path' if 'path' in rule else 'name'
            text += '[[skills.config]]\n' + selector + ' = ' + json.dumps(rule[selector]) + '\nenabled = ' + str(rule['enabled']).lower() + '\n\n'
        if state.get('tui_status_line') is not None:
            text += '[tui]\nstatus_line = ' + json.dumps(state['tui_status_line']) + '\n\n'
        (codex_home / 'config.toml').write_text(text)
    elif agent == 'claude':
        directory = home / '.claude/plugins'
        directory.mkdir(parents=True, exist_ok=True)
        (directory / 'known_marketplaces.json').write_text(json.dumps({name: {'source': {'source': 'directory', 'path': source}} for name, source in state['marketplaces'].items()}))
        (directory / 'installed_plugins.json').write_text(json.dumps({'version': 2, 'plugins': {p['id']: [p] for p in state['plugins']}}))
        settings_path = home / '.claude/settings.json'
        if not settings_path.is_symlink():
            settings = json.loads(settings_path.read_text()) if settings_path.exists() else {}
            settings['enabledPlugins'] = {p['id']: p['enabled'] for p in state['plugins']}
            settings_path.write_text(json.dumps(settings))


def apply_codex_edit(edit):
    key_path = edit['keyPath']
    if key_path == 'marketplaces.dotfiles.source':
        state['marketplaces']['dotfiles'] = edit['value']
    elif key_path == 'skills.config' and edit.get('mergeStrategy') == 'replace':
        state['skills_config'] = edit['value']
    elif key_path == 'hooks.state':
        state.setdefault('hooks_state', {}).update(edit['value'])
    elif key_path == 'tui.status_line':
        state['tui_status_line'] = edit['value']
    else:
        plugin_id = re.fullmatch(r'plugins\."([^"]+)"\.enabled', key_path).group(1)
        row = next((p for p in state['plugins'] if p['pluginId'] == plugin_id), None)
        if row is None:
            row = state.setdefault('config_only_plugins', {}).setdefault(plugin_id, {})
        row['enabled'] = edit['value']


def mutation():
    with (home / 'plugin-calls').open('a') as stream:
        stream.write(agent + ' ' + ' '.join(args) + '\n')
    if os.environ.get('TEST_PLUGIN_EXIT') and args[:2] in (['plugin', 'install'], ['plugin', 'add']):
        sys.exit(int(os.environ['TEST_PLUGIN_EXIT']))


if args == ['seed']:
    release = packages.release_path(catalog)
    release.mkdir(parents=True)
    for plugin in catalog['plugins']:
        package = packages.package_path(catalog, plugin)
        package.mkdir(parents=True)
        # Upstream also ships skills the catalog omits or strips with mcp_only.
        for skill in plugin['skills'] + plugin.get('omit_skills', []):
            path = package / 'skills' / skill / 'SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text('---\nname: ' + skill + '\ndescription: Fixture\n---\n')
        if plugin.get('mcp_only'):
            (package / 'skills/template-skill').mkdir(parents=True)
            (package / 'skills/template-skill/SKILL.md').write_text('template')
            (package / 'commands').mkdir(parents=True)
            (package / 'commands/demo.md').write_text('demo')
        if plugin.get('mcp'):
            if plugin.get('strip_mcp_headers'):
                (package / '.mcp.json').write_text(json.dumps({
                    plugin['id'].split('@')[0]: {
                        'type': 'http',
                        'url': 'https://example.invalid/mcp',
                        'headers': {'Authorization': 'Bearer ${TOKEN}'},
                    }
                }))
            else:
                (package / '.mcp.json').write_text('{"mcpServers":{"fixture":{"command":"node"}}}')
    packages.finish_release(catalog, release)
    for skill in (ROOT / 'agents/skills').iterdir():
        if (skill / 'SKILL.md').is_file():
            for directory in ('.agents', '.claude', '.gemini/config'):
                subprocess.run([str(ROOT / 'scripts/link-file'), str(skill), str(home / directory / 'skills' / skill.name)], check=True, stdout=subprocess.DEVNULL)
elif args == ['--version']:
    if agent == 'claude':
        print('2.1.294 (Claude Code)')
    elif agent == 'agy':
        print('agy 1.5.14')
    else:
        print('codex-cli 0.157.0')
elif agent == 'agy' and args[:2] == ['plugin', 'list']:
    output(agy_list_plugins())
elif agent == 'agy' and args[:2] == ['plugin', 'install']:
    mutation()
    source = Path(args[2])
    manifest = json.loads((source / '.claude-plugin/plugin.json').read_text())
    name = manifest.get('name') or source.name
    target = agy_config_dir / 'plugins' / name
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True)
    (target / 'plugin.json').write_text(json.dumps({'name': name, 'version': manifest['version']}, indent=2) + '\n')
    if (source / 'skills').is_dir():
        shutil.copytree(source / 'skills', target / 'skills')
    if (source / '.mcp.json').is_file():
        raw_mcp = json.loads((source / '.mcp.json').read_text())
        servers = raw_mcp.get('mcpServers', raw_mcp)
        (target / 'mcp_config.json').write_text(json.dumps({'mcpServers': servers}, indent=2) + '\n')
elif agent == 'agy' and args[:2] in (['plugin', 'enable'], ['plugin', 'disable']):
    mutation()
    name = args[2]
    config_path = agy_config_dir / 'config.json'
    config = json.loads(config_path.read_text()) if config_path.is_file() else {}
    config.setdefault('plugins', {})[name] = {'enabled': args[1] == 'enable'}
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(json.dumps(config, indent=2) + '\n')
elif agent == 'agy' and args[:2] == ['plugin', 'uninstall']:
    mutation()
    name = args[2]
    target = agy_config_dir / 'plugins' / name
    if target.exists():
        shutil.rmtree(target)
    config_path = agy_config_dir / 'config.json'
    if config_path.is_file():
        config = json.loads(config_path.read_text())
        config.get('plugins', {}).pop(name, None)
        config_path.write_text(json.dumps(config, indent=2) + '\n')
elif args[:3] == ['plugin', 'marketplace', 'add']:
    mutation()
    path = Path(args[3])
    # Codex reads its native marketplace file first, like the real CLI.
    native = path / '.agents/plugins/marketplace.json'
    manifest = json.loads((native if agent == 'codex' and native.is_file() else path / '.claude-plugin/marketplace.json').read_text())
    state['marketplaces'][manifest['name']] = str(path)
    save()
elif args[:2] == ['plugin', 'list']:
    output(state['plugins'] if agent == 'claude' else {'installed': state['plugins'], 'available': []})
elif args[:2] in (['plugin', 'install'], ['plugin', 'add'], ['plugin', 'update']):
    mutation()
    plugin_id = args[2]
    name, market = plugin_id.split('@')
    source = Path(state['marketplaces'][market]) / 'plugins' / name
    version = json.loads((source / '.claude-plugin/plugin.json').read_text())['version']
    target_home = codex_home if agent == 'codex' else home / '.claude'
    target = target_home / 'plugins/cache' / market / name / version
    if not target.exists():
        shutil.copytree(source, target)
    key = 'pluginId' if agent == 'codex' else 'id'
    state['plugins'] = [p for p in state['plugins'] if p[key] != plugin_id]
    state['plugins'].append({key: plugin_id, 'scope': 'user', 'installed': True, 'enabled': True, 'version': version, 'installPath': str(target)})
    save()
elif args[:2] in (['plugin', 'enable'], ['plugin', 'disable']):
    row = next(p for p in state['plugins'] if p['id'] == args[2])
    wanted = args[1] == 'enable'
    if row['enabled'] == wanted:
        print('Plugin already has that enabled state', file=sys.stderr)
        sys.exit(1)
    mutation()
    row['enabled'] = wanted
    save()
elif args[:2] in (['plugin', 'uninstall'], ['plugin', 'remove']):
    mutation()
    key = 'pluginId' if agent == 'codex' else 'id'
    state['plugins'] = [p for p in state['plugins'] if p[key] != args[2]]
    state.get('config_only_plugins', {}).pop(args[2], None)
    save()
elif agent == 'codex' and args == ['app-server', '--stdio']:
    for line in sys.stdin:
        if not line.strip():
            continue
        request = json.loads(line)
        method = request.get('method')
        if method == 'initialized':
            continue
        elif method == 'initialize':
            output({'id': request['id'], 'result': {}})
        elif method == 'config/read':
            entries = {name: {'source_type': 'local', 'source': path} for name, path in state['marketplaces'].items()}
            # Like the real app-server, report an unset skills table as null.
            config = {'marketplaces': entries, 'plugins': codex_plugin_config(),
                      'skills': {'config': state['skills_config']} if state.get('skills_config') else None,
                      'tui': {'status_line': state['tui_status_line']} if state.get('tui_status_line') is not None else None}
            output({'id': request['id'], 'result': {'config': config}})
        elif method == 'config/value/write':
            mutation()
            apply_codex_edit(request['params'])
            save()
            print(json.dumps({'method': 'config/changed', 'params': {}}) + '\n' + json.dumps({'id': request['id'], 'result': {}}), flush=True)
        elif method == 'config/batchWrite':
            mutation()
            for edit in request['params'].get('edits', []):
                apply_codex_edit(edit)
            save()
            print(json.dumps({'method': 'config/changed', 'params': {}}) + '\n' + json.dumps({'id': request['id'], 'result': {}}), flush=True)
        elif method == 'hooks/list':
            hooks_file = codex_home / 'hooks.json'
            rows = []
            if hooks_file.is_file():
                hooks_data = json.loads(hooks_file.read_text()).get('hooks', {})
                trusted = state.get('hooks_state', {})
                for event, groups in hooks_data.items():
                    for idx, group in enumerate(groups):
                        for hidx, handler in enumerate(group.get('hooks', [])):
                            key = f'{event}:{idx}:{hidx}'
                            current_hash = hashlib.sha256(json.dumps(handler, sort_keys=True).encode()).hexdigest()[:16]
                            status = 'trusted' if trusted.get(key, {}).get('trusted_hash') == current_hash else 'untrusted'
                            rows.append({
                                'key': key,
                                'command': handler.get('command', ''),
                                'sourcePath': str(hooks_file),
                                'currentHash': current_hash,
                                'trustStatus': status,
                            })
            output({'id': request['id'], 'result': {'data': [{'hooks': rows}]}})
        else:
            sys.exit(93)
else:
    print('Unexpected fixture call: ' + agent + ' ' + ' '.join(args), file=sys.stderr)
    sys.exit(92)
