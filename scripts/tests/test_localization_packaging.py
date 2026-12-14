"""Dependency-free tests for external Iron Tanks translation import and JAR checks."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import shutil
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
import embed_localizations as loc


class LocalizationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = self.root / 'Localizations'
        self.english = self.root / 'en_us.json'
        self.guide = self.root / 'guide-en_us.json'
        self.staged = self.root / 'stage'
        self.jar = self.root / 'test.jar'
        self.save(self.english, {'item.irontanks.test': 'Test tank'})
        self.save(self.guide, {'format': 1, 'language': 'en_us', 'pages': {'irontanks/test': ['Test']}})
        self.save(self.source / 'irontanks/lang/ru_ru.json', {'item.irontanks.test': 'Бак'})
        self.save(self.source / 'irontanks/guide/text/ru_ru.json',
                  {'format': 1, 'language': 'ru_ru', 'pages': {'irontanks/test': ['Тест']}})
        self.save(self.source / 'irontanks/guide/languages.json', {
            'format': 1, 'default': 'en_us',
            'languages': {
                'en_us': {'name': 'English (US)', 'fallback': []},
                'ru_ru': {'name': 'Русский', 'fallback': ['en_us']},
            },
            'aliases': {'ru_ua': 'ru_ru'},
        })

    @staticmethod
    def save(path: Path, data: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')

    def stage_localizations(self, source: Path | None = None) -> int:
        return loc.main(['stage', '--root', str(self.root), '--cache', str(self.root / 'cache'),
                         '--source', str(source or self.source), '--output', str(self.staged),
                         '--english', str(self.english), '--english-guide', str(self.guide)])

    def make_jar(self, extra: dict[str, bytes] | None = None, duplicate: bool = False):
        resources = loc.resource_files(self.source, self.english, self.guide)
        resources.update(loc.english_files(self.english, self.guide))
        with ZipFile(self.jar, 'w') as jar:
            for dest, path in resources.items():
                jar.writestr(dest, loc.packaged_resource_bytes(dest, path))
            for dest, data in (extra or {}).items():
                jar.writestr(dest, data)
            if duplicate:
                jar.writestr('assets/irontanks/lang/ru_ru.json', b'{}')

    def verify(self):
        return loc.main(['verify-jar', '--source', str(self.source),
                         '--english', str(self.english), '--english-guide', str(self.guide),
                         '--jar', str(self.jar)])

    def test_staging_keeps_canonical_english_and_guide_language_index(self):
        self.save(self.source / 'irontanks/lang/en_us.json', {'item.irontanks.test': 'Wrong English'})
        self.save(self.source / 'irontanks/guide/text/en_us.json', {'pages': {}})
        self.assertEqual(self.stage_localizations(), 0)
        self.assertFalse((self.staged / 'assets/irontanks/lang/en_us.json').exists())
        self.assertFalse((self.staged / 'assets/irontanks/guide/text/en_us.json').exists())
        self.assertEqual(
            (self.staged / 'assets/irontanks/lang/ru_ru.json').read_bytes(),
            (self.source / 'irontanks/lang/ru_ru.json').read_bytes())
        self.assertEqual(
            (self.staged / 'assets/irontanks/guide/languages.json').read_bytes(),
            (self.source / 'irontanks/guide/languages.json').read_bytes())
        self.assertEqual(json.loads(self.english.read_text())['item.irontanks.test'], 'Test tank')

    def test_jar_contains_exactly_the_requested_localizations(self):
        self.make_jar()
        self.assertEqual(self.verify(), 0)

    def test_missing_or_stale_resources_fail_verification(self):
        self.make_jar({'assets/irontanks/lang/zz_zz.json': b'{}'})
        self.assertEqual(self.verify(), 1)

    def test_buildcraft_translations_must_not_leak(self):
        self.make_jar({'assets/buildcraft/lang/ru_ru.json': b'{}'})
        self.assertEqual(self.verify(), 1)

    def test_duplicate_jar_resources_fail(self):
        self.make_jar(duplicate=True)
        self.assertEqual(self.verify(), 1)

    def test_duplicate_json_keys_fail(self):
        (self.source / 'irontanks/lang/ru_ru.json').write_text(
            '{"item.irontanks.test":"one","item.irontanks.test":"two"}', encoding='utf-8')
        self.assertEqual(self.stage_localizations(), 1)

    def test_guide_locale_and_manifest_must_match(self):
        self.save(self.source / 'irontanks/guide/text/ru_ru.json',
                  {'format': 1, 'language': 'de_de', 'pages': {}})
        self.assertEqual(self.stage_localizations(), 1)

    def test_pages_only_guide_translation_is_normalized_for_game_and_verified(self):
        # BCCE-team/Localizations/irontanks/guide/text/lt_lt.json currently has
        # just {"pages": ...}, without "format" or "language".
        self.save(self.source / 'irontanks/lang/lt_lt.json', {'item.irontanks.test': 'Bakas'})
        pages = {'irontanks/test': ['Bandymas']}
        self.save(self.source / 'irontanks/guide/text/lt_lt.json', {'pages': pages})
        index = json.loads((self.source / 'irontanks/guide/languages.json').read_text(encoding='utf-8'))
        index['languages']['lt_lt'] = {'name': 'Lietuvių', 'fallback': ['en_us']}
        self.save(self.source / 'irontanks/guide/languages.json', index)

        self.assertEqual(self.stage_localizations(), 0)
        staged = json.loads((self.staged / 'assets/irontanks/guide/text/lt_lt.json').read_text('utf-8'))
        self.assertEqual(staged, {'format': 1, 'language': 'lt_lt', 'pages': pages})
        self.assertEqual(json.loads((self.source / 'irontanks/guide/text/lt_lt.json').read_text('utf-8')),
                         {'pages': pages})  # do not rewrite upstream checkout
        self.make_jar()
        self.assertEqual(self.verify(), 0)

    def test_raw_pages_only_json_in_jar_fails_verification(self):
        self.save(self.source / 'irontanks/guide/text/ru_ru.json',
                  {'pages': {'irontanks/test': ['Тест']}})
        resources = loc.resource_files(self.source, self.english, self.guide)
        resources.update(loc.english_files(self.english, self.guide))
        with ZipFile(self.jar, 'w') as jar:
            for dest, path in resources.items():
                jar.write(path, dest)  # intentionally bypass compatibility normalization
        self.assertEqual(self.verify(), 1)

    def test_partial_or_incorrect_guide_header_is_still_rejected(self):
        for malformed in (
            {'language': 'ru_ru', 'pages': {}},
            {'format': 1, 'pages': {}},
            {'format': 2, 'language': 'ru_ru', 'pages': {}},
            {'format': 1, 'language': 'de_de', 'pages': {}},
            {'pages': {'irontanks/test': 'not a list'}},
            {'pages': {'irontanks/test': [42]}},
        ):
            with self.subTest(malformed=malformed):
                self.save(self.source / 'irontanks/guide/text/ru_ru.json', malformed)
                self.assertEqual(self.stage_localizations(), 1)

    def test_no_other_mod_translations_are_copied(self):
        self.save(self.source / 'buildcraft/lang/ru_ru.json', {'anything': 'not iron tanks'})
        self.assertEqual(self.stage_localizations(), 0)
        self.assertEqual(len(list(self.staged.rglob('*.json'))), 3)

    def test_offline_mode_requires_checkout(self):
        self.assertEqual(loc.main(['stage', '--root', str(self.root),
                                   '--output', str(self.staged), '--cache', str(self.root / 'cache'),
                                   '--english', str(self.english), '--english-guide', str(self.guide),
                                   '--offline']), 1)

    def test_restage_drops_removed_language_resources(self):
        self.assertEqual(self.stage_localizations(), 0)
        for path in ('irontanks/lang/ru_ru.json', 'irontanks/guide/text/ru_ru.json'):
            (self.source / path).unlink()
        self.save(self.source / 'irontanks/lang/de_de.json', {'item.irontanks.test': 'Tank'})
        self.save(self.source / 'irontanks/guide/text/de_de.json',
                  {'format': 1, 'language': 'de_de', 'pages': {'irontanks/test': ['Test']}})
        index_path = self.source / 'irontanks/guide/languages.json'
        index = json.loads(index_path.read_text('utf-8'))
        del index['languages']['ru_ru']
        index['languages']['de_de'] = {'name': 'Deutsch', 'fallback': ['en_us']}
        index['aliases'] = {}
        self.save(index_path, index)
        self.assertEqual(self.stage_localizations(), 0)
        self.assertFalse(any(self.staged.rglob('ru_ru.json')))
        self.assertEqual(len(list(self.staged.rglob('de_de.json'))), 2)

    @unittest.skipUnless(shutil.which('git'), 'Git is required for checkout integration tests')
    def test_automatic_checkout_refreshes_pins_and_offline_cache(self):
        # Real local Git remote; no network or synthetic mock of git commands.
        repo = self.root / 'remote'
        shutil.copytree(self.source, repo)
        loc.git('init', '-q', '-b', 'main', cwd=repo)
        loc.git('config', 'user.name', 'Localization Test', cwd=repo)
        loc.git('config', 'user.email', 'localization@example.invalid', cwd=repo)
        loc.git('add', '.', cwd=repo)
        loc.git('commit', '-qm', 'initial', cwd=repo)
        first = loc.git('rev-parse', 'HEAD', cwd=repo)
        lang = 'irontanks/lang/ru_ru.json'
        self.save(repo / lang, {'item.irontanks.test': 'Updated'})
        loc.git('add', '.', cwd=repo)
        loc.git('commit', '-qm', 'update', cwd=repo)
        second = loc.git('rev-parse', 'HEAD', cwd=repo)
        # A discovered sibling exists but may not override a specified ref/remote.
        mod_root = self.root / 'IronTanks'
        mod_root.mkdir()
        cache = self.root / 'cache'
        args = ['stage', '--root', str(mod_root), '--cache', str(cache),
                '--output', str(self.staged), '--english', str(self.english),
                '--english-guide', str(self.guide), '--remote', repo.as_uri()]
        # Default without explicit overrides finds the sibling, even offline.
        self.assertEqual(loc.main(args[:-2] + ['--offline']), 0)
        self.assertFalse(cache.exists())
        self.assertEqual(loc.main(args + ['--ref', first]), 0)
        self.assertEqual(loc.git('rev-parse', 'HEAD', cwd=cache), first)
        self.assertEqual((self.staged / ('assets/' + lang)).read_bytes(), (self.source / lang).read_bytes())
        self.assertEqual(loc.main(args + ['--ref', 'main']), 0)
        self.assertEqual(loc.git('rev-parse', 'HEAD', cwd=cache), second)
        self.assertEqual((self.staged / ('assets/' + lang)).read_bytes(), (repo / lang).read_bytes())
        self.assertEqual(loc.main(args + ['--ref', 'main', '--offline']), 0)
        self.assertEqual(loc.main(args + ['--ref', first, '--offline']), 1)
        self.assertEqual(loc.main(args + ['--ref', second, '--offline']), 0)
        self.assertEqual(loc.main(args[:-2] + ['--remote', 'https://example.invalid/other.git', '--offline']), 1)
        # An explicit checkout remains authoritative even if ref/remote are given.
        self.assertEqual(loc.main(args + ['--source', str(self.source), '--ref', first]), 0)
        self.assertEqual((self.staged / ('assets/' + lang)).read_bytes(), (self.source / lang).read_bytes())

    def test_build_gradle_integration_and_release_separation(self):
        for path in ('builds/legacy/build.forge.gradle', 'build-logic/neoforge-target.gradle',
                     'build-logic/fabric-target.gradle'):
            gradle = (ROOT / path).read_text(encoding='utf-8')
            for required in ('stageIronTanksLocalizations', 'localizationOutput',
                             "rootProject.tasks.named('stageIronTanksLocalizations')",
                             'resources.setSrcDirs([stageIronTanksLocalizations,',
                             'dependsOn stageIronTanksLocalizations', 'DuplicatesStrategy.EXCLUDE',
                             "filesMatching('assets/irontanks/guide/languages.json')"):
                self.assertIn(required, gradle)
            self.assertNotIn('scripts/embed_localizations.py', gradle)
        shared = (ROOT / 'build-logic/localizations.gradle').read_text(encoding='utf-8')
        self.assertIn("tasks.register('stageIronTanksLocalizations', Exec)", shared)
        self.assertIn('outputs.upToDateWhen { false }', shared)
        self.assertIn('scripts/embed_localizations.py', shared)
        for generation in ('legacy', 'modern', '26.X', 'fabric-legacy', 'fabric-modern'):
            controller = (ROOT / 'builds' / generation / 'stonecutter.gradle.kts').read_text('utf-8')
            self.assertIn('apply(from = rootProject.file("../../build-logic/localizations.gradle"))', controller)
        ci = (ROOT / '.github/workflows/ci.yml').read_text(encoding='utf-8')
        publish = (ROOT / '.github/workflows/publish.yml').read_text(encoding='utf-8')
        self.assertIn('ref: ${{ needs.validate.outputs.localizations_sha }}', ci)
        self.assertNotIn('Kira-NT/mc-publish', ci)
        self.assertIn('Kira-NT/mc-publish@v3', publish)
        self.assertEqual(publish.count('uses: Kira-NT/mc-publish@v3'), 15)
        self.assertIn('ref: ${{ needs.metadata.outputs.localizations_sha }}', publish)
        self.assertIn('MODRINTH_DEPENDENCIES:', publish)
        self.assertIn('CURSEFORGE_DEPENDENCIES:', publish)
        for generation in ('legacy', 'modern', '26.X', 'fabric-legacy', 'fabric-modern'):
            self.assertIn(f'irontanks-release-{generation}', publish)
            self.assertIn(f'builds/{generation}/gradlew', ci)
        for target in ('26.1.2', '26.2', '26.3'):
            self.assertIn(f'Publish {target} NeoForge', publish)
        self.assertIn('Publish 26.3 Fabric', publish)



if __name__ == '__main__':
    unittest.main()
