"""All Fabric ports: resource codecs, exact parity and loader-specific bootstrap contracts."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_layout import load_properties, materialize_target, target_ids
from fabric_port_resources import (FABRIC_VERSIONS, load_resource_maps, recipe_directory,
                                   result_id, string_ingredient, validate_recipe_map)
from verify_fabric_release_jar import validate


class AllFabricTargets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_properties()
        cls.tmp = tempfile.TemporaryDirectory(prefix='irontanks-all-fabric-')
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.roots = {}
        for mc in FABRIC_VERSIONS:
            for target in (mc+'-fabric', mc+('-forge' if mc == '1.20.1' else '-neoforge')):
                cls.roots[target] = materialize_target(target, Path(cls.tmp.name)/target, cls.config)

    def test_exact_fabric_matrix(self):
        self.assertEqual(len(target_ids(self.config)), 15)
        self.assertEqual({t for t in target_ids(self.config) if t.endswith('-fabric')},
                         {mc+'-fabric' for mc in FABRIC_VERSIONS})

    def test_all_recipes_and_guards_preserve_reference(self):
        for mc in FABRIC_VERSIONS:
            with self.subTest(minecraft=mc):
                target = mc+'-fabric'
                resources = self.roots[target]/'src/main/resources'
                recipes, tags = load_resource_maps(resources, mc)
                validate_recipe_map(recipes, tags, mc)
                original = self.roots[mc+('-forge' if mc == '1.20.1' else '-neoforge')]/'src/main/resources/data/irontanks'/recipe_directory(mc)
                original = {f.stem:json.loads(f.read_text('utf-8')) for f in original.glob('*.json')}
                self.assertEqual(recipes.keys(), original.keys())
                for name,r in recipes.items():
                    self.assertEqual(r['pattern'],original[name]['pattern'],name)
                    self.assertEqual(result_id(r),result_id(original[name]),name)
                    self.assertEqual(r['result'].get('count',1),original[name]['result'].get('count',1),name)
                    for v in r['key'].values():
                        self.assertFalse(string_ingredient(v).startswith('#forge:'),name)
                for alloy, substitute in [('stainless_steel','steel'),('tungsten_steel','tungsten')]:
                    members=tags['ingots/'+alloy]['values']
                    self.assertIn({'id':'#c:ingots/'+substitute,'required':False},members)
                    if mc=='1.20.1':
                        self.assertIn({'id':'#c:'+substitute+'_ingots','required':False},members)
                # No old JSON codec or loader metadata in the effective resource pack.
                inactive = 'recipe' if mc=='1.20.1' else 'recipes'
                self.assertFalse((resources/'data/irontanks'/inactive).exists())
                self.assertFalse((resources/'META-INF/mods.toml').exists())
                self.assertFalse((resources/'META-INF/neoforge.mods.toml').exists())
                loot_dir='loot_tables' if mc=='1.20.1' else 'loot_table'
                self.assertEqual(len(list((resources/'data/irontanks'/loot_dir/'blocks').glob('*.json'))),13)
                block_tags='blocks' if mc=='1.20.1' else 'block'
                self.assertTrue((resources/'data/minecraft/tags'/block_tags/'mineable/pickaxe.json').is_file())
                if mc not in ('1.20.1','1.21.1'):
                    self.assertEqual(len(list((resources/'assets/irontanks/items').glob('*.json'))),27)

    def test_render_layers_and_old_api_are_selected(self):
        for mc in FABRIC_VERSIONS:
            with self.subTest(minecraft=mc):
                target=mc+'-fabric'
                package=self.roots[target]/'src/main/java/com/indemnity83/irontanks'
                client=(package/'client/IronTanksClient.java').read_text('utf-8')
                layers=(package/'client/TankRenderLayers.java').read_text('utf-8')
                items=(package/'common/registry/IronTanksItems.java').read_text('utf-8')
                void=(package/'common/blockentity/VoidTankTile.java').read_text('utf-8')
                upgrade=(package/'common/item/UpgradeItem.java').read_text('utf-8')
                self.assertIn('TankRenderLayers.register();',client)
                self.assertEqual(client.count('registerTankRenderer(IronTanksBlockEntities.'),3)
                self.assertNotRegex(upgrade,r'@Override\s+public InteractionResult onItemUseFirst')
                if mc in ('1.20.1','1.21.1'):
                    self.assertIn('BlockRenderLayerMap.INSTANCE.putBlocks',layers)
                    self.assertNotIn('TooltipDisplay',items)
                    self.assertIn('level.isClientSide)',void)
                elif mc=='1.21.11':
                    self.assertIn('BlockRenderLayerMap.putBlock',layers)
                    self.assertIn('TooltipDisplay',items)
                else:
                    self.assertIn('quad.chunkLayer(ChunkSectionLayer.CUTOUT)',layers)
                    self.assertIn('createGeometryKey',layers)
                if mc=='26.4.1':
                    self.assertIn('new BlockEntityRendererProvider<>()',client)
                    self.assertIn('PlatformClientRegistration.renderers().registerBlockEntityRenderer(type, factory)',client)
                    neo=(self.roots['26.4.1-neoforge']/'src/main/java/com/indemnity83/irontanks/client/IronTanksClientEvents.java').read_text('utf-8')
                    self.assertIn('new BlockEntityRendererProvider<>()',neo)

    def test_release_jar_codec_for_every_version(self):
        for mc in FABRIC_VERSIONS:
            with self.subTest(minecraft=mc):
                res=self.roots[mc+'-fabric']/'src/main/resources'
                jar=Path(self.tmp.name)/(mc+'.jar')
                with ZipFile(jar,'w') as archive:
                    meta=json.loads((res/'fabric.mod.json').read_text('utf-8'))
                    meta['version']='test+'+mc+'+fabric'
                    archive.writestr('fabric.mod.json',json.dumps(meta))
                    archive.writestr('com/indemnity83/irontanks/Test.class', b'Lnet/minecraft/class_1937;')
                    for f in (res/'data/irontanks').rglob('*.json'):
                        archive.write(f,f.relative_to(res).as_posix())
                self.assertEqual(validate(jar,'test',mc),0)

    def test_remapped_and_named_jar_packaging_are_separate(self):
        gradle=(ROOT/'build-logic/fabric-target.gradle').read_text('utf-8')
        self.assertIn('mappings loom.officialMojangMappings()',gradle)
        self.assertIn('modImplementation bcceCoordinate',gradle)
        self.assertIn('implementation bcceCoordinate',gradle)
        self.assertIn("remapping ? tasks.named('remapJar') : tasks.named('jar', Jar)",gradle)
        for gen,token in [('fabric-legacy',"id 'fabric-loom' version '1.8.13'"),
                          ('fabric-modern',"id 'net.fabricmc.fabric-loom-remap' version '1.18.4'"),
                          ('26.X',"id 'net.fabricmc.fabric-loom' version '1.19.7'")]:
            self.assertIn(token,(ROOT/'builds'/gen/'build.fabric.gradle').read_text('utf-8'))


if __name__ == '__main__':
    unittest.main()
