#!/usr/bin/env python3
"""Pinned package integrity, native installation, self-healing, deduplication, and health."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'agents/plugins'))
import package_store as packages

CATALOG = json.loads((ROOT / 'agents/plugins/catalog.json').read_text())


class PluginInstallation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.bin = self.home / 'bin'
        self.bin.mkdir()
        for name in ('claude', 'codex', 'agy', 'node', 'npm', 'pnpm'):
            (self.bin / name).symlink_to(ROOT / 'scripts/tests/plugin-cli.py')
        self.env = dict(os.environ, HOME=str(self.home), PATH=str(self.bin) + os.pathsep + os.environ['PATH'])
        self.env.pop('CODEX_HOME', None)
        subprocess.run([sys.executable, str(ROOT / 'scripts/tests/plugin-cli.py'), 'seed'], env=self.env, check=True)

    def run_command(self, args, expected=0, **extra):
        result = subprocess.run(args, env=dict(self.env, **extra), capture_output=True, text=True)
        if expected is not None:
            self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def install(self, expected=0, **extra):
        return self.run_command(['bash', str(ROOT / 'agents/plugins/install.sh')], expected, **extra)

    def manage(self, action, expected=0):
        return self.run_command([sys.executable, str(ROOT / 'agents/plugins/manage.py'), action], expected)

    def release(self):
        return self.home / '.local/share/agent-plugins/releases' / packages.digest(CATALOG)

    def snapshot(self):
        return {str(p.relative_to(self.home)): (p.lstat().st_mtime_ns, p.readlink().as_posix() if p.is_symlink() else hashlib.sha256(p.read_bytes()).hexdigest()) for p in self.home.rglob('*') if p.is_file() or p.is_symlink()}

    def test_install_rerun_all_homes_including_orca_accounts_and_no_duplicate_exports(self):
        custom = self.home / 'custom-codex'
        orca = self.home / 'Library/Application Support/orca/codex-runtime-home/home'
        account = self.home / 'Library/Application Support/orca/codex-accounts/acct-1/home'
        orca.mkdir(parents=True)
        account.mkdir(parents=True)
        self.install(CODEX_HOME=str(custom))
        before = (self.home / 'plugin-calls').read_text()
        self.install(CODEX_HOME=str(custom))
        self.assertEqual(before, (self.home / 'plugin-calls').read_text())
        for directory in (self.home / '.codex', custom, orca, account):
            rows = json.loads((directory / 'mock-plugins.json').read_text())['plugins']
            self.assertEqual({p['pluginId'] for p in rows}, {p['id'] for p in CATALOG['plugins'] if p['codex']})
        agy_plugins = {p.name for p in (self.home / '.gemini/config/plugins').iterdir() if p.is_dir()}
        self.assertEqual(agy_plugins, {p['id'].split('@')[0] for p in CATALOG['plugins'] if p['agy']})
        # Export plugin skills only into clients that do not install that plugin natively; never duplicate native plugin skills.
        for plugin in CATALOG['plugins']:
            for skill in plugin['skills']:
                for client, host in packages.SKILL_HOSTS:
                    dest = self.home / host / 'skills' / skill
                    if plugin[client]:
                        self.assertFalse(dest.exists(), f'{host} should not duplicate native skill {skill}')
                    else:
                        self.assertTrue(dest.is_symlink(), f'{host} should export non-native skill {skill}')
                        self.assertEqual(dest.resolve(), (self.release() / 'plugins' / plugin['id'].split('@')[0] / 'skills' / skill).resolve())
        # Notion is mcp_only (no bundled template skills) and GitHub has PAT headers stripped in the shared release for OAuth clients.
        self.assertFalse((self.home / '.gemini/config/plugins/notion/skills').exists())
        gh_mcp = json.loads((self.release() / 'plugins/github/.mcp.json').read_text())
        self.assertNotIn('headers', gh_mcp['mcpServers']['github'])

    def test_disabled_pinned_plugin_enabled_without_reinstallation(self):
        self.install()
        path = self.home / '.codex/mock-plugins.json'
        data = json.loads(path.read_text())
        data['plugins'][0]['enabled'] = False
        version = data['plugins'][0]['version']
        path.write_text(json.dumps(data))
        before = (self.home / 'plugin-calls').read_text()
        self.manage('codex')
        after = json.loads(path.read_text())['plugins'][0]
        self.assertTrue(after['enabled'])
        self.assertEqual(after['version'], version)
        self.assertEqual((self.home / 'plugin-calls').read_text()[len(before):], 'codex app-server --stdio\n')

    def test_native_failure_propagates(self):
        output = self.install(expected=42, TEST_PLUGIN_EXIT='42')
        self.assertIn('exit 42', output)
        self.assertFalse((self.home / '.codex/mock-plugins.json').exists())

    def test_retired_plugins_removed_and_other_marketplaces_preserved(self):
        self.install()
        for agent in ('claude', 'codex'):
            key = 'id' if agent == 'claude' else 'pluginId'
            path = self.home / ('.' + agent) / 'mock-plugins.json'
            state = json.loads(path.read_text())
            for plugin_id in ('retired@dotfiles', 'keep@personal'):
                state['plugins'].append({key: plugin_id, 'scope': 'user', 'installed': True, 'enabled': True, 'version': 'old'})
            if agent == 'codex':
                state['config_only_plugins'] = {'pyright-lsp@dotfiles': {'enabled': True}, 'local@personal': {'enabled': True}}
            path.write_text(json.dumps(state))
            self.manage(agent)
            actual = json.loads(path.read_text())
            ids = {p[key] for p in actual['plugins']}
            self.assertNotIn('retired@dotfiles', ids)
            self.assertIn('keep@personal', ids)
            self.assertTrue({p['id'] for p in CATALOG['plugins'] if p[agent]}.issubset(ids))
            if agent == 'codex':
                self.assertFalse(actual['config_only_plugins']['pyright-lsp@dotfiles']['enabled'])
                self.assertTrue(actual['config_only_plugins']['local@personal']['enabled'])
        before = (self.home / 'plugin-calls').read_text()
        self.manage('claude')
        self.manage('codex')
        self.assertEqual(before, (self.home / 'plugin-calls').read_text())

    def test_doctor_rejects_unsupported_codex_plugin_without_changes(self):
        self.install()
        path = self.home / '.codex/config.toml'
        with path.open('a') as stream:
            stream.write('\n[plugins."pyright-lsp@dotfiles"]\nenabled = true\n')
        before = self.snapshot()
        output = self.manage('doctor', expected=1)
        self.assertIn('pyright-lsp@dotfiles', output)
        self.assertEqual(before, self.snapshot())

    def test_codex_cleans_stale_release_skill_rules_and_keeps_personal_rules(self):
        self.install()
        path = self.home / '.codex/mock-plugins.json'
        state = json.loads(path.read_text())
        stale = str((self.home / '.local/share/agent-plugins/releases').resolve() / '0000000000000000/plugins/slack/skills/slack-messaging/SKILL.md')
        state['skills_config'] = [{'name': 'personal', 'enabled': False}, {'path': stale, 'enabled': False}]
        path.write_text(json.dumps(state))
        self.manage('codex')
        rules = json.loads(path.read_text())['skills_config']
        self.assertEqual(rules, [{'name': 'personal', 'enabled': False}])

    def test_doctor_detects_stale_duplicate_exported_plugin_skills_and_export_retires_them(self):
        self.install()
        stale_link = self.home / '.agents/skills/slack-messaging'
        stale_link.symlink_to(self.release() / 'plugins/slack/skills/slack-messaging')
        before = self.snapshot()
        output = self.manage('doctor', expected=1)
        self.assertIn('no duplicate export slack-messaging', output)
        self.assertEqual(before, self.snapshot())
        retire_out = self.manage('export')
        self.assertIn('[RETIRE] ' + str(stale_link), retire_out)
        self.assertFalse(stale_link.is_symlink())
        self.manage('doctor')

    def test_codex_turns_off_catalog_disabled_plugins_in_every_home(self):
        disabled = set(CATALOG['codex_disabled_plugins'])
        self.assertTrue(disabled)
        custom = self.home / 'custom-codex'
        self.install(CODEX_HOME=str(custom))
        for directory in (self.home / '.codex', custom):
            state = json.loads((directory / 'mock-plugins.json').read_text())
            self.assertEqual({plugin_id: {'enabled': False} for plugin_id in disabled},
                             {k: v for k, v in state.get('config_only_plugins', {}).items() if k in disabled})
        path = self.home / '.codex/mock-plugins.json'
        state = json.loads(path.read_text())
        turned_on = sorted(disabled)[0]
        state['config_only_plugins'][turned_on] = {'enabled': True}
        path.write_text(json.dumps(state))
        config = self.home / '.codex/config.toml'
        table = '[plugins.' + json.dumps(turned_on) + ']\nenabled = '
        self.assertIn(table + 'false', config.read_text())
        config.write_text(config.read_text().replace(table + 'false', table + 'true'))
        output = self.manage('doctor', expected=1)
        self.assertIn('Turned off in the catalog but enabled: ' + turned_on, output)
        self.manage('codex')
        self.assertFalse(json.loads(path.read_text())['config_only_plugins'][turned_on]['enabled'])

    def test_conflicting_marketplace_is_preserved(self):
        self.install()
        path = self.home / '.claude/plugins/known_marketplaces.json'
        data = json.loads(path.read_text())
        data['dotfiles']['source']['path'] = str(self.home / 'unrelated')
        path.write_text(json.dumps(data))
        before = (self.home / 'plugin-calls').read_text()
        output = self.install(expected=1)
        self.assertIn('points elsewhere', output)
        self.assertEqual(before, (self.home / 'plugin-calls').read_text())

    def test_codex_canonicalized_old_release_moves_to_stable_pointer(self):
        self.install()
        previous = self.release().with_name('previous-release')
        previous.mkdir()
        (previous / 'receipt.json').write_text('{}')
        path = self.home / '.codex/mock-plugins.json'
        state = json.loads(path.read_text())
        state['marketplaces']['dotfiles'] = str(previous)
        path.write_text(json.dumps(state))
        self.manage('codex')
        self.assertEqual(json.loads(path.read_text())['marketplaces']['dotfiles'], str(self.home / '.local/share/agent-plugins/marketplace'))

    def test_export_retires_links_of_plugins_dropped_from_the_catalog_and_preserves_local_skills(self):
        self.install()
        previous = self.release().with_name('previous-release')
        package = previous / 'plugins/retired'
        (package / 'skills/retired-skill').mkdir(parents=True)
        (package / 'skills/retired-skill/SKILL.md').write_text('retired instructions')
        (previous / 'receipt.json').write_text(json.dumps({'catalog': {'plugins': [{
            'id': 'retired@dotfiles', 'root_link': '.retired-root',
            'skills': ['retired-skill', 'kept-local', 'kept-foreign']}]}, 'files': {}}))
        stale = [self.home / '.agents/skills/retired-skill', self.home / '.claude/skills/retired-skill', self.home / '.retired-root']
        for path in stale[:2]:
            path.symlink_to(package / 'skills/retired-skill')
        stale[2].symlink_to(package)
        local = self.home / '.agents/skills/kept-local'
        local.mkdir()
        (local / 'SKILL.md').write_text('my local skill')
        elsewhere = self.home / 'elsewhere/kept-foreign'
        elsewhere.mkdir(parents=True)
        foreign = self.home / '.claude/skills/kept-foreign'
        foreign.symlink_to(elsewhere)
        output = self.manage('export')
        for path in stale:
            self.assertFalse(path.is_symlink(), path)
            self.assertIn('[RETIRE] ' + str(path), output)
        self.assertEqual((local / 'SKILL.md').read_text(), 'my local skill')
        self.assertEqual(foreign.resolve(), elsewhere.resolve())
        self.assertNotIn('[RETIRE]', self.manage('export'))

    def test_modified_package_rejected_before_export_and_doctor_fails_unverified_caches(self):
        self.install()
        target = self.release() / 'plugins/frontend-design/skills/frontend-design/SKILL.md'
        target.write_text('changed upstream instructions')
        self.assertIn('missing or modified', self.manage('export', expected=1))
        output = self.manage('doctor', expected=1)
        self.assertIn('[FAIL] shared packages', output)
        self.assertIn('[FAIL] claude frontend-design@dotfiles', output)
        self.assertIn('[FAIL] agy frontend-design', output)

    def test_doctor_detects_and_reconcile_heals_modified_native_cache(self):
        self.install()
        plugin = next(p for p in CATALOG['plugins'] if p['id'] == 'frontend-design@dotfiles')
        version = packages.plugin_version(CATALOG, plugin)
        for client in ('.claude', '.codex'):
            cache = self.home / client / 'plugins/cache/dotfiles/frontend-design' / version
            (cache / 'skills/frontend-design/SKILL.md').write_text('modified instructions')
        (self.home / '.gemini/config/plugins/frontend-design/skills/frontend-design/SKILL.md').write_text('modified instructions')
        output = self.manage('doctor', expected=1)
        self.assertIn('[FAIL] claude frontend-design@dotfiles', output)
        self.assertIn('[FAIL] ' + str(self.home / '.codex') + ' frontend-design', output)
        self.assertIn('[FAIL] agy frontend-design', output)
        # Re-running reconcile must self-heal every corrupted native cache instead of printing [SKIP].
        self.manage('claude')
        self.manage('codex')
        self.manage('agy')
        self.manage('doctor')

    def test_agy_enables_disabled_plugin_retires_dropped_and_preserves_unmanaged(self):
        self.install()
        config_path = self.home / '.gemini/config/config.json'
        config_path.write_text(json.dumps({'plugins': {'frontend-design': {'enabled': False}}}))
        retired = self.home / '.gemini/config/plugins/retired'
        retired.mkdir(parents=True)
        (retired / 'plugin.json').write_text(json.dumps({'name': 'retired', 'version': '0.1.0+dotfiles.0000000000000000'}))
        personal = self.home / '.gemini/config/plugins/personal'
        personal.mkdir(parents=True)
        (personal / 'plugin.json').write_text(json.dumps({'name': 'personal', 'version': '1.0.0'}))
        before_doc = self.snapshot()
        doc_out = self.manage('doctor', expected=1)
        self.assertIn('[FAIL] agy frontend-design', doc_out)
        self.assertIn('retired', doc_out)
        self.assertEqual(before_doc, self.snapshot())
        before = (self.home / 'plugin-calls').read_text()
        self.manage('agy')
        calls = (self.home / 'plugin-calls').read_text()[len(before):].splitlines()
        self.assertEqual(calls, ['agy plugin enable frontend-design', 'agy plugin uninstall retired'])
        self.assertFalse(retired.exists())
        self.assertTrue((personal / 'plugin.json').is_file())
        self.manage('doctor')

    def test_agy_refuses_to_overwrite_unmanaged_plugin_with_same_name(self):
        unmanaged = self.home / '.gemini/config/plugins/frontend-design'
        unmanaged.mkdir(parents=True)
        (unmanaged / 'plugin.json').write_text(json.dumps({'name': 'frontend-design', 'version': '9.9.9'}))
        output = self.manage('agy', expected=1)
        self.assertIn('not managed by dotfiles', output)
        self.assertEqual(json.loads((unmanaged / 'plugin.json').read_text())['version'], '9.9.9')


class ArchiveIntegrity(unittest.TestCase):
    def test_all_native_manifests_have_the_same_pinned_version_and_normalized_name(self):
        catalog = {'marketplace': 'dotfiles', 'plugins': [{'id': 'demo@dotfiles', 'version': '1.2.3', 'skills': []}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
                path = root / 'plugins/demo' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{"name":"Demo","version":"old"}')
            packages.finish_release(catalog, root)
            manifests = [json.loads((root / 'plugins/demo' / name).read_text()) for name in ('plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json')]
            self.assertEqual({m['version'] for m in manifests}, {manifests[0]['version']})
            self.assertEqual({m['name'] for m in manifests}, {'demo'})
            self.assertTrue(manifests[0]['version'].startswith('1.2.3+dotfiles.'))

    def test_mcp_only_and_strip_mcp_headers_transform_packages(self):
        catalog = {'marketplace': 'dotfiles', 'plugins': [
            {'id': 'notion@dotfiles', 'version': '0.1.1', 'skills': [], 'mcp': True, 'mcp_only': True, 'claude': True, 'codex': True, 'agy': True},
            {'id': 'github@dotfiles', 'version': '0.0.0', 'skills': [], 'mcp': True, 'strip_mcp_headers': True, 'claude': True, 'codex': True, 'agy': True},
        ]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            n = root / 'plugins/notion'
            (n / '.claude-plugin').mkdir(parents=True)
            (n / '.claude-plugin/plugin.json').write_text('{"name":"Notion","skills":"./skills/notion/"}')
            (n / '.mcp.json').write_text('{"mcpServers":{"notion":{"type":"http","url":"https://mcp.notion.com/mcp"}}}')
            (n / 'skills/notion/template').mkdir(parents=True)
            (n / 'skills/notion/template/SKILL.md').write_text('template')
            (n / 'commands').mkdir()
            (n / 'commands/cmd.md').write_text('cmd')
            g = root / 'plugins/github'
            (g / '.claude-plugin').mkdir(parents=True)
            (g / '.mcp.json').write_text('{"github":{"type":"http","url":"https://api.githubcopilot.com/mcp/","headers":{"Authorization":"Bearer ${GITHUB_PERSONAL_ACCESS_TOKEN}"}}}')
            packages.finish_release(catalog, root)
            self.assertFalse((n / 'skills').exists())
            self.assertFalse((n / 'commands').exists())
            n_manifest = json.loads((n / '.claude-plugin/plugin.json').read_text())
            self.assertEqual(n_manifest['name'], 'notion')
            self.assertNotIn('skills', n_manifest)
            g_mcp = json.loads((g / '.mcp.json').read_text())
            self.assertEqual(g_mcp, {'mcpServers': {'github': {'type': 'http', 'url': 'https://api.githubcopilot.com/mcp/'}}})

    def test_codex_marketplace_lists_codex_plugins_at_their_manifest_version(self):
        catalog = {'marketplace': 'dotfiles', 'plugins': [
            {'id': 'both@dotfiles', 'version': '1.0.0', 'skills': [], 'codex': True},
            {'id': 'claude-only@dotfiles', 'version': '1.0.0', 'skills': [], 'codex': False}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('both', 'claude-only'):
                (root / 'plugins' / name).mkdir(parents=True)
            packages.finish_release(catalog, root)
            codex = json.loads((root / '.agents/plugins/marketplace.json').read_text())
            claude = json.loads((root / '.claude-plugin/marketplace.json').read_text())
            self.assertEqual(codex['name'], 'dotfiles')
            self.assertEqual({p['name'] for p in claude['plugins']}, {'both', 'claude-only'})
            self.assertEqual([p['name'] for p in codex['plugins']], ['both'])
            entry = codex['plugins'][0]
            self.assertEqual(entry['source'], {'source': 'local', 'path': './plugins/both'})
            manifest = json.loads((root / 'plugins/both/.claude-plugin/plugin.json').read_text())
            self.assertEqual(entry['version'], manifest['version'])
            self.assertTrue(entry['version'].startswith('1.0.0+dotfiles.'))

    def test_omitted_upstream_skills_leave_the_release(self):
        catalog = {'marketplace': 'dotfiles', 'plugins': [{'id': 'demo@dotfiles', 'version': '1.0.0', 'skills': ['kept'], 'omit_skills': ['dropped']}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for skill in ('kept', 'dropped'):
                path = root / 'plugins/demo/skills' / skill / 'SKILL.md'
                path.parent.mkdir(parents=True)
                path.write_text('instructions')
            packages.finish_release(catalog, root)
            self.assertTrue((root / 'plugins/demo/skills/kept/SKILL.md').is_file())
            self.assertFalse((root / 'plugins/demo/skills/dropped').exists())
            self.assertFalse([name for name in json.loads((root / 'receipt.json').read_text())['files'] if '/dropped/' in name])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'plugins/demo/skills/kept/SKILL.md'
            path.parent.mkdir(parents=True)
            path.write_text('instructions')
            with self.assertRaisesRegex(ValueError, 'Omitted upstream skill is missing'):
                packages.finish_release(catalog, root)

    def test_download_checks_digest_and_preserves_complete_archive(self):
        content = b'archive fixture'
        source = {'repo': 'owner/repo', 'revision': 'a' * 40, 'sha256': hashlib.sha256(content).hexdigest()}
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / 'source.tgz'
            with patch('urllib.request.urlopen', return_value=io.BytesIO(content)):
                packages.download(source, target)
            self.assertEqual(target.read_bytes(), content)
            with patch('urllib.request.urlopen', return_value=io.BytesIO(b'corrupt')):
                with self.assertRaisesRegex(ValueError, 'checksum mismatch'):
                    packages.download(source, target)

    def test_archive_subtree_retains_support_files_and_rejects_escape_and_empty(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            empty_archive = root / 'empty.tgz'
            with tarfile.open(empty_archive, 'w:gz'):
                pass
            with self.assertRaisesRegex(ValueError, 'archive is empty'):
                packages.unpack_package(empty_archive, 'plugin', root / 'empty-out')
            archive = root / 'source.tgz'
            with tarfile.open(archive, 'w:gz') as tar:
                for name, content in [('repo/plugin/skills/demo/SKILL.md', b'instructions'), ('repo/plugin/scripts/run.js', b'helper'), ('repo/other.txt', b'outside')]:
                    item = tarfile.TarInfo(name)
                    item.size = len(content)
                    tar.addfile(item, io.BytesIO(content))
            packages.unpack_package(archive, 'plugin', root / 'package')
            self.assertEqual((root / 'package/scripts/run.js').read_bytes(), b'helper')
            self.assertFalse((root / 'package/other.txt').exists())
            with tarfile.open(archive, 'w:gz') as tar:
                item = tarfile.TarInfo('repo/plugin/../../escape')
                tar.addfile(item, io.BytesIO(b''))
            with self.assertRaisesRegex(ValueError, 'Unsafe archive path'):
                packages.unpack_package(archive, 'plugin', root / 'package')
            self.assertFalse((root / 'escape').exists())


if __name__ == '__main__':
    unittest.main()
