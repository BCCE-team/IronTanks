"""Check runtime Iron Tanks names and capacity formatting before packaging."""
import os
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from embed_localizations import json_object
from source_layout import load_properties, target_ids, target_layout

MAIN = Path('src/main')
LANG = MAIN / 'resources/assets/irontanks/lang/en_us.json'
GUIDE = MAIN / 'resources/assets/irontanks/guide/text/en_us.json'
ITEMS = MAIN / 'java/com/indemnity83/irontanks/common/registry/IronTanksItems.java'
TRANSLATION_LITERAL = re.compile(r'"(irontanks\.(?:tooltip|guide)\.[a-z_]+(?:\.[a-z_]+)+)"')
ITEM_REGISTRATION = re.compile(r'\b(blockItem|upgrade)\("([a-z_]+)"')
PLACEHOLDER = re.compile(r'%(?:\d+\$)?[a-zA-Z%]')


def invalid_values(language, expected):
    return [key for key in sorted(expected)
            if not isinstance(language.get(key), str) or not language[key].strip()
            or language[key].strip() == key]


class EffectiveTranslationKeysTests(unittest.TestCase):
    def test_registered_names_and_tooltip_keys_have_english(self):
        properties = load_properties()
        for target in target_ids(properties):
            with self.subTest(target=target):
                effective = {Path(relative): source for relative, source in
                             target_layout(target, properties).effective_files().items()}
                names = ITEM_REGISTRATION.findall(effective[ITEMS].read_text('utf-8'))
                tanks = {name for kind, name in names if kind == 'blockItem'}
                upgrades = {name for kind, name in names if kind == 'upgrade'}
                self.assertTrue(tanks and upgrades)
                self.assertEqual(len(names), len(tanks) + len(upgrades))
                keys = {f'block.irontanks.{name}' for name in tanks}
                keys.update(f'item.irontanks.{name}' for name in upgrades)
                keys.update(f'irontanks.guide.{name}.body' for name in tanks)
                for relative, source in effective.items():
                    if relative.suffix == '.java':
                        keys.update(TRANSLATION_LITERAL.findall(source.read_text('utf-8')))
                english = json_object(effective[LANG])
                self.assertEqual(invalid_values(english, keys), [])
                self.assertEqual(PLACEHOLDER.findall(english['irontanks.tooltip.capacity']), ['%s'])

    def test_pinned_localizations_have_matching_keys_and_capacity_argument(self):
        supplied = os.environ.get('IRONTANKS_LOCALIZATIONS_DIR')
        checkout = Path(supplied) if supplied else ROOT / 'build/external/localizations'
        source = checkout / 'irontanks'
        if not source.is_dir() and supplied is None:
            self.skipTest('no external localization checkout; set IRONTANKS_LOCALIZATIONS_DIR')
        english = json_object(ROOT / 'source-shared' / LANG)
        pages = json_object(ROOT / 'source-shared' / GUIDE)['pages']
        self.assertTrue(source.is_dir(), str(source))
        locales = sorted(p for p in (source / 'lang').glob('*.json') if p.stem != 'en_us')
        self.assertTrue(locales, str(source))
        self.assertEqual({p.stem for p in locales},
                         {p.stem for p in (source / 'guide/text').glob('*.json')} - {'en_us'})
        for path in locales:
            with self.subTest(locale=path.stem):
                translations = json_object(path)
                self.assertEqual(set(translations), set(english))
                self.assertEqual(invalid_values(translations, english), [])
                self.assertIn(PLACEHOLDER.findall(translations['irontanks.tooltip.capacity']),
                              (['%s'], ['%1$s']))
                self.assertEqual(set(json_object(source / 'guide/text' / path.name)['pages']), set(pages))
