#!/usr/bin/env python3
"""Pinned package integrity, cache independence, native installation and health."""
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

    def test_install_rerun_all_homes_and_cache_independence(self):
        custom = self.home / 'custom-codex'
        orca = self.home / 'Library/Application Support/orca/codex-runtime-home/home'
        orca.mkdir(parents=True)
        self.install(CODEX_HOME=str(custom))
        before = (self.home / 'plugin-calls').read_text()
        self.install(CODEX_HOME=str(custom))
        self.assertEqual(before, (self.home / 'plugin-calls').read_text())
        for directory in (self.home / '.codex', custom, orca):
            rows = json.loads((directory / 'mock-plugins.json').read_text())['plugins']
            self.assertEqual({p['pluginId'] for p in rows}, {p['id'] for p in CATALOG['plugins'] if p['codex']})
        agy_plugins = {p.name for p in (self.home / '.gemini/config/plugins').iterdir() if p.is_dir()}
        self.assertEqual(agy_plugins, {p['id'].split('@')[0] for p in CATALOG['plugins'] if p['agy']})
        shutil.rmtree(self.home / '.codex/plugins/cache')
        shutil.rmtree(self.home / '.claude/plugins/cache')
        shutil.rmtree(self.home / '.gemini/config/plugins')
        self.manage('export')
        for plugin in CATALOG['plugins']:
            for skill in plugin['skills']:
                a = self.home / '.agents/skills' / skill
                b = self.home / '.claude/skills' / skill
                self.assertTrue((a / 'SKILL.md').is_file())
                self.assertEqual(a.resolve(), b.resolve())
                self.assertIn(self.release().resolve(), a.resolve().parents)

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

    def test_codex_hides_exported_plugin_skill_copies_and_keeps_other_rules(self):
        self.install()
        path = self.home / '.codex/mock-plugins.json'
        # Codex loads plugin skills from its own cache, so the copies exported into ~/.agents/skills for other agents must be disabled there.
        exported = {str((self.home / '.agents/skills' / skill / 'SKILL.md').resolve())
                    for plugin in CATALOG['plugins'] if plugin['codex'] for skill in plugin['skills']}
        self.assertTrue(exported)
        state = json.loads(path.read_text())
        self.assertEqual(exported, {rule['path'] for rule in state['skills_config'] if not rule['enabled']})
        stale = str((self.home / '.local/share/agent-plugins/releases').resolve() / '0000000000000000/plugins/slack/skills/block-kit/SKILL.md')
        state['skills_config'] = [{'name': 'personal', 'enabled': False}, {'path': stale, 'enabled': False}] + state['skills_config']
        path.write_text(json.dumps(state))
        self.manage('codex')
        rules = json.loads(path.read_text())['skills_config']
        self.assertIn({'name': 'personal', 'enabled': False}, rules)
        self.assertEqual(exported, {rule['path'] for rule in rules if 'path' in rule})

    def test_doctor_reports_exported_skills_codex_would_list_twice(self):
        self.install()
        self.assertNotIn('lists these plugin skills twice', self.manage('doctor', expected=None))
        config = self.home / '.codex/config.toml'
        config.write_text(config.read_text().split('[[skills.config]]')[0])
        output = self.manage('doctor', expected=1)
        self.assertIn(str(self.home / '.codex') + ' exported skill copies', output)
        self.assertIn('lists these plugin skills twice', output)

    def test_codex_turns_off_catalog_disabled_plugins_in_every_home(self):
        disabled = set(CATALOG['codex_disabled_plugins'])
        self.assertTrue(disabled)
        custom = self.home / 'custom-codex'
        self.install(CODEX_HOME=str(custom))
        for directory in (self.home / '.codex', custom):
            state = json.loads((directory / 'mock-plugins.json').read_text())
            self.assertEqual({plugin_id: {'enabled': False} for plugin_id in disabled},
                             {k: v for k, v in state.get('config_only_plugins', {}).items() if k in disabled})
        # A plugin that Codex turns back on is reported, then turned off again.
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

    def test_local_skill_collision_preflights_all_exports(self):
        path = self.home / '.agents/skills/frontend-design'
        path.mkdir()
        (path / 'SKILL.md').write_text('my local skill')
        self.assertIn('Refusing to replace local content', self.manage('export', expected=1))
        self.assertEqual((path / 'SKILL.md').read_text(), 'my local skill')
        self.assertFalse((self.home / '.agents/skills/slack-messaging').exists())

    def test_export_retires_links_of_plugins_dropped_from_the_catalog(self):
        self.install()
        previous = self.release().with_name('previous-release')
        package = previous / 'plugins/retired'
        (package / 'skills/retired-skill').mkdir(parents=True)
        (package / 'skills/retired-skill/SKILL.md').write_text('retired instructions')
        (previous / 'receipt.json').write_text(json.dumps({'catalog': {'plugins': [{
            'id': 'retired@dotfiles', 'root_link': '.retired-root',
            'skills': ['retired-skill', 'kept-local', 'kept-foreign', 'frontend-design']}]}, 'files': {}}))
        stale = [self.home / '.agents/skills/retired-skill', self.home / '.claude/skills/retired-skill', self.home / '.retired-root']
        for path in stale[:2]:
            path.symlink_to(package / 'skills/retired-skill')
        stale[2].symlink_to(package)
        # The old release exported these names too, but they are no longer its links.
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
        self.assertIn(self.release().resolve(), (self.home / '.agents/skills/frontend-design').resolve().parents)
        self.assertNotIn('[RETIRE]', self.manage('export'))

    def test_doctor_detects_damage_without_writing_or_running_clients(self):
        self.install()
        before = self.snapshot()
        self.manage('doctor')
        self.assertEqual(before, self.snapshot())
        (self.home / '.agents/skills/slack-messaging').unlink()
        before = self.snapshot()
        self.assertIn('[FAIL] .agents slack-messaging', self.manage('doctor', expected=1))
        self.assertEqual(before, self.snapshot())

    def test_modified_package_rejected_before_export(self):
        target = self.release() / 'plugins/slack/skills/slack-messaging/SKILL.md'
        target.write_text('changed upstream instructions')
        self.assertIn('missing or modified', self.manage('export', expected=1))
        self.assertFalse((self.home / '.agents/skills/slack-messaging').exists())

    def test_doctor_detects_modified_native_cache(self):
        self.install()
        plugin = next(p for p in CATALOG['plugins'] if p['id'] == 'frontend-design@dotfiles')
        for client in ('.claude', '.codex'):
            version = packages.plugin_version(CATALOG, plugin)
            cache = self.home / client / 'plugins/cache/dotfiles/frontend-design' / version
            (cache / 'skills/frontend-design/SKILL.md').write_text('modified instructions')
        (self.home / '.gemini/config/plugins/frontend-design/skills/frontend-design/SKILL.md').write_text('modified instructions')
        output = self.manage('doctor', expected=1)
        self.assertIn('[FAIL] claude frontend-design@dotfiles', output)
        self.assertIn('[FAIL] ' + str(self.home / '.codex') + ' frontend-design', output)
        self.assertIn('[FAIL] agy frontend-design', output)

    def test_agy_enables_disabled_plugin_retires_dropped_and_preserves_unmanaged(self):
        self.install()
        # Disable one dotfiles plugin in agy config.json and verify reconcile re-enables without reinstalling.
        config_path = self.home / '.gemini/config/config.json'
        config_path.write_text(json.dumps({'plugins': {'slack': {'enabled': False}}}))
        # Add both a retired dotfiles plugin and a separate user-managed plugin.
        retired = self.home / '.gemini/config/plugins/retired'
        retired.mkdir(parents=True)
        (retired / 'plugin.json').write_text(json.dumps({'name': 'retired', 'version': '0.1.0+dotfiles.0000000000000000'}))
        personal = self.home / '.gemini/config/plugins/personal'
        personal.mkdir(parents=True)
        (personal / 'plugin.json').write_text(json.dumps({'name': 'personal', 'version': '1.0.0'}))
        before_doc = self.snapshot()
        doc_out = self.manage('doctor', expected=1)
        self.assertIn('[FAIL] agy slack', doc_out)
        self.assertIn('retired', doc_out)
        self.assertEqual(before_doc, self.snapshot())
        before = (self.home / 'plugin-calls').read_text()
        self.manage('agy')
        calls = (self.home / 'plugin-calls').read_text()[len(before):].splitlines()
        self.assertEqual(calls, ['agy plugin enable slack', 'agy plugin uninstall retired'])
        self.assertFalse(retired.exists())
        self.assertTrue((personal / 'plugin.json').is_file())
        self.manage('doctor')

    def test_agy_refuses_to_overwrite_unmanaged_plugin_with_same_name(self):
        unmanaged = self.home / '.gemini/config/plugins/slack'
        unmanaged.mkdir(parents=True)
        (unmanaged / 'plugin.json').write_text(json.dumps({'name': 'slack', 'version': '9.9.9'}))
        output = self.manage('agy', expected=1)
        self.assertIn('not managed by dotfiles', output)
        self.assertEqual(json.loads((unmanaged / 'plugin.json').read_text())['version'], '9.9.9')


class ArchiveIntegrity(unittest.TestCase):
    def test_all_native_manifests_have_the_same_pinned_version(self):
        catalog = {'marketplace': 'dotfiles', 'plugins': [{'id': 'demo@dotfiles', 'version': '1.2.3', 'skills': []}]}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json'):
                path = root / 'plugins/demo' / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('{"name":"demo","version":"old"}')
            packages.finish_release(catalog, root)
            versions = {json.loads((root / 'plugins/demo' / name).read_text())['version'] for name in ('plugin.json', '.codex-plugin/plugin.json', '.claude-plugin/plugin.json')}
            self.assertEqual(len(versions), 1)
            self.assertTrue(versions.pop().startswith('1.2.3+dotfiles.'))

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
            # Codex names its cache directory after this version, and the doctor expects the pinned one.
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
        # A catalog that omits a skill upstream no longer ships is a mistake, not a silent no-op.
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

    def test_archive_subtree_retains_support_files_and_rejects_escape(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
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
