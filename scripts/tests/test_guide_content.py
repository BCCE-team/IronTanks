"""Lock the native flat tank catalog and its legacy resource mirrors together."""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_layout import load_properties, target_ids, target_layout
from verify_port import BLOCK_SPECS, UPGRADE_SPECS

SHARED = ROOT / 'source-shared'
PACKAGE = 'com/indemnity83/irontanks'
JAVA = 'src/main/java/' + PACKAGE + '/common/guide/IronTanksGuide.java'
ASSETS = 'src/main/resources/assets/irontanks/'
GUIDE = SHARED / JAVA
LANG = SHARED / ASSETS / 'lang/en_us.json'
TANKS = {name.lower() for name in BLOCK_SPECS}
UPGRADES = {name.lower() for name in UPGRADE_SPECS}


def data(relative):
    return json.loads((SHARED / ASSETS / relative).read_text(encoding='utf-8'))


def stacks(text):
    return re.findall(r'<recipes_usages stack="irontanks:([^"]+)"/>', text)


def expected_upgrades(tank):
    return {name.lower() for name, (source, result) in UPGRADE_SPECS.items()
            if tank.upper() in (source, result)}


class GuideContentTests(unittest.TestCase):
    def test_one_native_category_and_one_entry_per_registered_tank(self):
        source = GUIDE.read_text(encoding='utf-8')
        array = re.search(r'String\[\] TANKS = \{(.*?)\};', source, re.S).group(1)
        names = re.findall(r'"([a-z_]+)"', array)
        self.assertEqual(len(names), len(TANKS))
        self.assertEqual(set(names), TANKS)
        self.assertEqual(source.count('content.guideSection('), 1)
        self.assertIn('var root = content.id("guide");', source)
        self.assertIn('GuideSection.builder(root, "irontanks.guide.section.root")', source)
        self.assertNotIn('.parent(', source)
        self.assertIn('for (int index = 0; index < TANKS.length; index++)', source)
        self.assertEqual(source.count('content.guideEntry('), 1)
        self.assertIn('GuideEntry.builder(content.id("guide/" + name), root, titleKey)', source)
        self.assertIn('.icon(itemId)', source)
        self.assertIn('.page(GuidePages.textKey("irontanks.guide." + name + ".body"))', source)
        self.assertEqual(source.count('.page('), 1)
        self.assertIn('if (registered) return;', source)
        self.assertNotRegex(source, r'guide/(?:tanks|upgrades)|String\[\] UPGRADES')

    def test_all_tank_documents_have_correct_capacities_recipes_and_links(self):
        lang = data('lang/en_us.json')
        expected = {'irontanks.guide.section.root'} | {
            f'irontanks.guide.{t}.body' for t in TANKS
        }
        self.assertEqual({k for k in lang if k.startswith('irontanks.guide.')}, expected)
        self.assertEqual(lang['irontanks.guide.section.root'], 'Iron Tanks')
        seen = set()
        for tank in TANKS:
            with self.subTest(tank=tank):
                body = lang[f'irontanks.guide.{tank}.body']
                capacity = BLOCK_SPECS[tank.upper()][1]
                self.assertIn(f'{capacity * 1000:,} mB', body)
                self.assertIn('Operation', body)
                self.assertIn('Obtaining and crafting', body)
                self.assertIn('In-place upgrades', body)
                self.assertIn('Related tanks', body)
                self.assertNotRegex(body, r'\{\{bc_text:|\bTODO\b|\bTBD\b')
                self.assertNotIn('%', body.replace('%%', ''))
                recipe_stacks = stacks(body)
                self.assertEqual(len(recipe_stacks), len(set(recipe_stacks)))
                self.assertEqual(set(recipe_stacks), expected_upgrades(tank) |
                                 (set() if tank == 'creative_tank' else {tank}))
                for name in expected_upgrades(tank):
                    self.assertIn(lang['item.irontanks.' + name], body)
                seen.update(set(recipe_stacks) & UPGRADES)
                for target in re.findall(r'\]\((irontanks:[^)]+)\)', body):
                    self.assertIn(target, {'irontanks:guide/' + t for t in TANKS})
        self.assertEqual(seen, UPGRADES)
        self.assertIn('there is no Iron to Silver in-place upgrade item', lang['irontanks.guide.iron_tank.body'])
        self.assertIn('never the contents of an adjacent tank', lang['irontanks.guide.void_tank.body'])
        self.assertIn('without reducing the stored amount', lang['irontanks.guide.creative_tank.body'])

    def test_legacy_resources_mirror_native_tank_catalog(self):
        manifest = data('guide/original_manifest.json')['entries']
        layouts = data('guide/page_layouts.json')['pages']
        pages = data('guide/text/en_us.json')['pages']
        names = {'irontanks/block/' + t for t in TANKS}
        self.assertEqual(len(manifest), len(TANKS))
        self.assertEqual({e['page'] for e in manifest}, names)
        self.assertEqual(set(layouts), names)
        self.assertEqual(set(pages), names)
        registry = (SHARED / ASSETS / 'guide/registry/irontanks.txt').read_text('utf-8')
        self.assertEqual(set(re.findall(r'^block_full "fluid" "([^"]+)"', registry, re.M)), TANKS)
        self.assertNotRegex(registry, r'(?m)^item ')
        for page in names:
            with self.subTest(page=page):
                tank = page.split('/')[-1]
                layout = layouts[page]
                slots = pages[page]
                used = list(map(int, re.findall(r'\{\{bc_text:(\d+)\}\}', layout['template'])))
                self.assertEqual(len(slots), layout['slots'])
                self.assertEqual(used, list(range(len(slots))))
                self.assertTrue(all(isinstance(s, str) and s.strip() for s in slots))
                document = re.sub(r'\{\{bc_text:(\d+)\}\}', lambda m: slots[int(m[1])], layout['template'])
                self.assertEqual(set(stacks(document)), expected_upgrades(tank) |
                                 (set() if tank == 'creative_tank' else {tank}))
                for target in re.findall(r'\]\(irontanks:block/([^)]+)\)', document):
                    self.assertIn(target, TANKS)

    def test_all_eight_targets_use_the_same_catalog_and_have_its_recipes(self):
        props = load_properties()
        targets = target_ids(props)
        self.assertEqual(len(targets), 8)
        paths = [JAVA, ASSETS + 'lang/en_us.json', ASSETS + 'guide/original_manifest.json',
                 ASSETS + 'guide/page_layouts.json', ASSETS + 'guide/text/en_us.json',
                 ASSETS + 'guide/registry/irontanks.txt']
        for target in targets:
            with self.subTest(target=target):
                files = target_layout(target, props).effective_files()
                for path in paths:
                    self.assertEqual(files[path], SHARED / path)
                recipe_outputs = set()
                for name, path in files.items():
                    if re.match(r'src/main/resources/data/irontanks/recipes?/[^/]+\.json$', name):
                        result = json.loads(path.read_text('utf-8'))['result']
                        recipe_outputs.add(result.get('id', result.get('item')))
                self.assertEqual(recipe_outputs, {'irontanks:' + name for name in (TANKS | UPGRADES) - {'creative_tank'}})


if __name__ == '__main__':
    unittest.main()
