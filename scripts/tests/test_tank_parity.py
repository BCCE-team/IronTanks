"""Static source-contract tests for original Iron Tanks behavior on every loader/MC target.

These tests intentionally do not emulate Minecraft. They lock the addon to the
native BCCE BlockTank/TileTank stack and ensure ordinary tiers cannot acquire
custom fluid transfer, mixing or void/creative behavior in future ports.
"""
from __future__ import annotations

import json
from pathlib import Path
import re
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_layout import load_properties, materialize_target, target_ids
from verify_port import BLOCK_SPECS

PACKAGE = 'com/indemnity83/irontanks'
TARGETS = ('1.19.2-forge', '1.20.1-forge', '1.21.1-neoforge', '1.21.11-neoforge', '26.1.2-neoforge', '26.1.2-fabric', '26.2-neoforge', '26.2-fabric', '26.3-neoforge', '26.3-fabric', '26.4-neoforge', '26.4-fabric', '1.20.1-fabric', '1.21.1-fabric', '1.21.11-fabric')
SPECIALS = {'VOID_TANK', 'CREATIVE_TANK'}


class OriginalTankContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_properties()
        cls.tmp = tempfile.TemporaryDirectory(prefix='irontanks-parity-')
        cls.roots = {
            target: materialize_target(target, Path(cls.tmp.name) / target, cls.config)
            for target in TARGETS
        }

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def java(self, target: str, subpath: str) -> str:
        return (self.roots[target] / 'src/main/java' / PACKAGE / subpath).read_text(encoding='utf-8')

    def test_all_pinned_targets_are_independent_builds(self):
        self.assertEqual(tuple(target_ids(self.config)), TARGETS)
        for target in TARGETS:
            with self.subTest(target=target):
                prefix = f'target.{target}.'
                expected_version = '8.0.34' if (target.startswith('26.4-') or target.endswith('-fabric') and target != '26.3-fabric') else ('8.0.30' if target.endswith('-fabric') else '8.0.26')
                expected_range = f'>={expected_version}' if target.endswith('-fabric') else ('[8.0.34,)' if target.startswith('26.4-') else '[8.0.24,)')
                self.assertEqual(self.config[prefix+'buildcraft.version'],
                                 expected_version + '+' + target.replace('-', '+'))
                self.assertEqual(self.config[prefix+'buildcraft.version_range'], expected_range)
                if target.startswith('26.'):
                    self.assertEqual(self.config[prefix+'java.version'], '25')
                    self.assertEqual(self.config[prefix+'source.family'], '26.X')
                    self.assertEqual(self.config[prefix+'deps.minecraft'], target.split('-')[0])

    def test_all_normal_tank_tiles_use_native_buildcraft_storage_and_physics(self):
        inherited_methods = ('update', 'fill', 'drain', 'balanceTankFluids',
                             'getConnectedTanks', 'canConnectTo', 'onActivated',
                             'getTankCapacity', 'getFluidInTank')
        for target in TARGETS:
            with self.subTest(target=target):
                java = self.java(target, 'common/blockentity/TankTile.java')
                self.assertIn('class TankTile extends TileTank', java)
                self.assertRegex(java, r'super\(type,\s*capacityMb,\s*pos,\s*state\)')
                self.assertIn('tankBlock.getCapacityMb()', java)
                for method in inherited_methods:
                    self.assertNotRegex(java, rf'\b(?:void|boolean|int|FluidStack|List<.*>)\s+{method}\s*\(')

    def test_every_normal_tier_registers_plain_buildcraft_stackable_tank(self):
        for target in TARGETS:
            with self.subTest(target=target):
                java = self.java(target, 'common/registry/IronTanksBlocks.java')
                normal = re.search(r'NORMAL_TANKS\s*=\s*List\.of\((.*?)\);', java, flags=re.S)
                self.assertIsNotNone(normal)
                normal_fields = set(re.findall(r'\b[A-Z_]+_TANK\b', normal.group(1)))
                self.assertEqual(normal_fields, set(BLOCK_SPECS) - SPECIALS)
                for name in normal_fields:
                    self.assertIn('new StackableTankBlock(', java[java.index(name+' ='):].split(';',1)[0])
                for special in SPECIALS:
                    self.assertNotIn(special, normal.group(1))

    def test_original_tank_properties_and_capacity_units_are_not_changed(self):
        for target in TARGETS:
            with self.subTest(target=target):
                stackable = self.java(target, 'common/block/StackableTankBlock.java')
                block = self.java(target, 'common/block/TankBlock.java')
                self.assertIn('extends BlockTank', block)
                self.assertIn('implements ITankBlockConnector', stackable)
                self.assertIn('capacityBuckets * MILLIBUCKETS_PER_BUCKET', block)
                self.assertIn('MILLIBUCKETS_PER_BUCKET = 1_000', block)
                self.assertIn('new TankTile(pos, state, getCapacityMb())', block)
                self.assertIn('properties.strength(hardness, resistance)', block)
                self.assertNotRegex(block, r'\b(?:fill|drain|update|balanceTankFluids)\s*\(')

    def test_end_caps_cull_at_vertical_buildcraft_tank_joints(self):
        # BCCE's tank uses an occluding block and cullface-tagged end caps.
        # An addon that calls noOcclusion() on its normal tank block disables
        # this native adjacent-face optimization and leaves visible internal caps.
        models = ROOT / 'source-shared/src/main/resources/assets/irontanks/models/block'
        base = json.loads((models / 'tank_base.json').read_text(encoding='utf-8'))
        element, = base['elements']
        self.assertEqual(element['from'], [2, 0, 2])
        self.assertEqual(element['to'], [14, 16, 14])
        self.assertEqual(base['render_type'], 'cutout')
        for direction in ('up', 'down'):
            self.assertEqual(element['faces'][direction]['cullface'], direction)
        for direction in ('north', 'south', 'west', 'east'):
            self.assertNotIn('cullface', element['faces'][direction])

        for name in (set(BLOCK_SPECS) - SPECIALS):
            stem = name.lower()
            for variant in ('', '_joined_below'):
                with self.subTest(model=stem+variant):
                    tier = json.loads((models / (stem+variant+'.json')).read_text(encoding='utf-8'))
                    self.assertEqual(tier['parent'], 'irontanks:block/tank_base')

        for target in TARGETS:
            with self.subTest(target=target):
                normal = self.java(target, 'common/block/TankBlock.java')
                self.assertIn('extends BlockTank', normal)
                self.assertIn('super(properties.strength(hardness, resistance).requiresCorrectToolForDrops());', normal)
                self.assertNotRegex(normal, r'super\(properties\.strength\(hardness, resistance\).*?\.noOcclusion\(')
                for name in ('Void', 'Creative'):
                    special = self.java(target, f'common/block/{name}TankBlock.java')
                    self.assertIn('createProperties().noOcclusion()', special)
                    self.assertIn('properties.noOcclusion()', special)

    def test_stackable_tank_end_caps_follow_buildcraft_column_join_state(self):
        # A model cullface is not by itself a reliable seam contract for every
        # translucent tank tier. The renderer must skip *both* vertical caps
        # when the upper tank's BCCE JOINED_BELOW state declares a real joint.
        for target in TARGETS:
            with self.subTest(target=target):
                stackable = self.java(target, 'common/block/StackableTankBlock.java')
                self.assertIn('implements ITankBlockConnector', stackable)
                self.assertIn('boolean skipRendering(BlockState state, BlockState other, Direction side)', stackable)
                self.assertIn('other.getBlock() instanceof ITankBlockConnector', stackable)
                self.assertRegex(stackable, r'side == Direction\.DOWN\s*&& joinsTankBelow\(state\)')
                self.assertRegex(stackable, r'side == Direction\.UP\s*&& joinsTankBelow\(other\)')
                self.assertIn('return super.skipRendering(state, other, side);', stackable)
                self.assertIn('getStateDefinition().getProperty("joined_below")', stackable)
                self.assertNotIn('buildcraft.lib.internal', stackable)

        # Creative/void tanks are deliberately non-connectors; do not hide
        # their end caps even when physically adjacent to ordinary tanks.
        for name in ('VoidTankBlock', 'CreativeTankBlock'):
            src = (ROOT / 'source-shared/src/main/java' / PACKAGE / 'common/block' / (name+'.java')).read_text(encoding='utf-8')
            self.assertIn('extends TankBlock', src)
            self.assertNotIn('implements ITankBlockConnector', src)

    def test_in_world_upgrades_preserve_existing_fluids(self):
        for target in TARGETS:
            with self.subTest(target=target):
                java = self.java(target, 'common/item/UpgradeItem.java')
                self.assertIn('oldTank.tank.getFluid().copy()', java)
                self.assertIn('copySharedProperties(oldState, toBlock.defaultBlockState())', java)
                self.assertIn('newTank.tank.setFluid(fluid)', java)
                self.assertIn('newTank.balanceTankFluids()', java)
                self.assertIn('newTank.sendNetworkUpdate(', java)
                self.assertIn('level.setBlock(pos, oldState, Block.UPDATE_ALL)', java)
                self.assertGreater(java.index('heldStack.shrink(1)'), java.index('newTank.tank.setFluid(fluid)'))
                self.assertIn('Block.UPDATE_ALL', java)

    def test_special_tanks_cannot_share_void_or_creative_fluid_with_column(self):
        for target in TARGETS:
            with self.subTest(target=target):
                for kind in ('Void', 'Creative'):
                    src = self.java(target, f'common/blockentity/{kind}TankTile.java')
                    self.assertRegex(src, r'boolean\s+canConnectTo\(TileTank\s+other,\s*Direction\s+direction\)\s*\{\s*return false;')
                self.assertIn('TRANSFER_PER_TICK = 80', self.java(target, 'common/blockentity/VoidTankTile.java'))
                self.assertIn('FluidAction.SIMULATE', self.java(target, 'common/blockentity/CreativeTankTile.java'))
                self.assertNotIn('extends StackableTankBlock', self.java(target, 'common/block/VoidTankBlock.java'))

    def test_neoforge_fluid_action_is_inherited_from_buildcraft_tank(self):
        # NeoForge 26.3 removed its legacy IFluidHandler. BCCE keeps the
        # FluidAction contract on TileTank's inherited fluid-handler interface.
        # Directly importing NeoForge's old nested enum breaks 26.3 compilation.
        old_import = 'import net.neoforged.neoforge.fluids.capability.IFluidHandler.FluidAction;'
        for target in TARGETS:
            if not target.endswith('-neoforge'):
                continue
            for kind in ('Void', 'Creative'):
                with self.subTest(target=target, tank=kind):
                    src = self.java(target, f'common/blockentity/{kind}TankTile.java')
                    self.assertIn(f'class {kind}TankTile extends TankTile', src)
                    self.assertIn('FluidAction.', src)
                    self.assertNotIn(old_import, src)

    def test_all_use_correct_platform_fluid_capabilities(self):
        for target in TARGETS:
            with self.subTest(target=target):
                mod = self.java(target, 'IronTanks.java')
                reg = self.java(target, 'common/registry/IronTanksBlockEntities.java')
                self.assertIn('normalTankBlocks()', reg)
                if target.endswith('-forge'):
                    # Forge inherits its fluid handler from BCCE TileTank; unlike
                    # NeoForge there is no explicit block-entity capability event.
                    self.assertIn('BlockEntityType.Builder.of(TankTile::new', reg)
                    self.assertIn('IronTanksBlockEntities.register(modBus)', mod)
                elif target == '1.21.1-neoforge':
                    self.assertIn('IronTanksBlockEntities.TANK.get()', mod)
                    self.assertIn('IronTanksBlockEntities.VOID_TANK.get()', mod)
                    self.assertIn('Capabilities.FluidHandler.BLOCK', mod)
                elif target.endswith('fabric'):
                    self.assertIn('FabricStorageLookups.registerAddonType(', mod)
                    self.assertIn('IronTanksBlockEntities.TANK.get()', mod)
                    self.assertIn('IronTanksBlockEntities.VOID_TANK.get()', mod)
                    self.assertNotIn('net.neoforged.', mod)
                else:
                    self.assertIn('IronTanksBlockEntities.TANK.get()', mod)
                    self.assertIn('IronTanksBlockEntities.VOID_TANK.get()', mod)
                    self.assertIn('Capabilities.Fluid.BLOCK', mod)
                    self.assertIn('TransferInterop.exportFluids(', mod)

    def test_26x_resources_pack_and_items_are_complete(self):
        for target in (t for t in TARGETS if t.startswith('26.')):
            with self.subTest(target=target):
                root = self.roots[target] / 'src/main/resources'
                self.assertTrue((root/('fabric.mod.json' if target.endswith('fabric') else 'META-INF/neoforge.mods.toml')).is_file())
                pack = json.loads((root/'pack.mcmeta').read_text(encoding='utf-8'))['pack']
                prefix = f'target.{target}.'
                self.assertEqual(float(pack['pack_format']), float(self.config[prefix+'pack.format']))
                if not target.endswith('fabric'):
                    self.assertEqual(float(pack['forge:data_pack_format']), float(self.config[prefix+'pack.data_format']))
                else:
                    self.assertEqual(float(pack['min_format']), float(self.config[prefix+'pack.resource_format']))
                items = list((root/'assets/irontanks/items').glob('*.json'))
                recipes = list((root/'data/irontanks/recipe').glob('*.json'))
                loot = list((root/'data/irontanks/loot_table/blocks').glob('*.json'))
                self.assertEqual(len(recipes), 30)
                self.assertEqual(len(items), len(list((root/'assets/irontanks/models/item').glob('*.json'))))
                self.assertEqual(len(loot), len(BLOCK_SPECS))
                self.assertTrue((root/'data/minecraft/tags/block/mineable/pickaxe.json').is_file())

    def test_26x_can_be_preprocessed_without_remnants_or_legacy_chat_format(self):
        for target in (t for t in TARGETS if t.startswith('26.')):
            with self.subTest(target=target):
                roots = list((self.roots[target]/'src/main/java').rglob('*.java'))
                self.assertEqual(len(roots), 15 if target.endswith('-fabric') else 14)
                for java_file in roots:
                    data = java_file.read_text(encoding='utf-8')
                    self.assertNotIn('//? ', data)
                    self.assertNotIn('import net.minecraft.ChatFormatting;', data)
                upgrade = self.java(target, 'common/item/UpgradeItem.java')
                self.assertNotRegex(upgrade, r'@Override\s+public InteractionResult onItemUseFirst')
                self.assertIn('public InteractionResult useOn(', upgrade)

    def test_fabric_bootstrap_storage_and_upgrade_priority(self):
        for target in (t for t in TARGETS if t.endswith('-fabric')):
            with self.subTest(target=target):
                self.assert_fabric_bootstrap(target)

    def assert_fabric_bootstrap(self, target):
        mod = self.java(target, 'IronTanks.java')
        client = self.java(target, 'client/IronTanksClient.java')
        blocks = self.java(target, 'common/registry/IronTanksBlocks.java')
        items = self.java(target, 'common/registry/IronTanksItems.java')
        meta = json.loads((self.roots[target] / 'src/main/resources/fabric.mod.json').read_text(encoding='utf-8'))
        self.assertIn('implements ModInitializer', mod)
        self.assertLess(mod.index('IronTanksBlocks.register();'), mod.index('IronTanksBlockEntities.register();'))
        self.assertEqual(mod.count('FabricStorageLookups.registerAddonType('), 3)
        self.assertIn('UseBlockCallback.EVENT.register(', mod)
        self.assertIn('upgrade.useOn(new UseOnContext(player, hand, hit))', mod)
        self.assertIn('instanceof UpgradeItem upgrade', mod)
        self.assertIn('implements ClientModInitializer', client)
        self.assertEqual(client.count('registerTankRenderer(IronTanksBlockEntities.'), 3)
        self.assertIn('new RenderTank(context)', client)
        self.assertIn('RegistryCompat.registerBlock(', blocks)
        self.assertIn('RegistryCompat.registerItem(', items)
        if target not in ('1.20.1-fabric', '1.21.1-fabric'):
            self.assertIn('useBlockDescriptionPrefix()', items)
        self.assertNotIn('net.neoforged', mod + client + blocks + items)
        self.assertEqual(meta['depends']['buildcraftlib'], self.config[f'target.{target}.buildcraft.version_range'])
        self.assertEqual(meta['depends']['minecraft'], target.split('-')[0])
        self.assertEqual(meta['entrypoints']['main'], ['com.indemnity83.irontanks.IronTanks'])
        self.assertEqual(meta['entrypoints']['client'], ['com.indemnity83.irontanks.client.IronTanksClient'])
        gradle = (ROOT/'build-logic/fabric-target.gradle').read_text(encoding='utf-8')
        self.assertIn('implementation bcceCoordinate', gradle)
        self.assertIn('stageIronTanksLocalizations', gradle)
        self.assertIn("includeGroup 'bcce.github.release'", gradle)
        self.assertIn("requiredProperty('buildcraft.sha256')", gradle)
        self.assertIn("metadataSources { artifact() }", gradle)
        self.assertIn('verifyBCCEFabricArtifact', gradle)
        self.assertNotIn('irontanksBCCE263FabricJar', gradle)
        expected_sha = {
            '26.3-fabric': '38b3ebdb7bf0b1f2b145fd82ce23604c123d0c5e5e1e50b8206b81a6e888ae51',
            '26.4-fabric': '4f52258688bfd2a811979d16b59fffc96f7bf49120dbabc0ccd0971cd04980f9',
        }
        expected_sha.update({'1.20.1-fabric': '443f3f6f072620a801a21f013bcc5522ff0afebcd0de472efcf5846372a1f0ec', '1.21.1-fabric': '2b112e06bc8f7fda27a74d86c15898ad0cf9118819283fb2ccda31b530e748d4', '1.21.11-fabric': '755e0c6d79e3bbffcdc34f7b968d62c7866ef97402651de41cab27b986a46c8a', '26.1.2-fabric': 'fd8fab9abd48032399d85639abffb7554878f5a9dc5b3ebaf363c42709146bd4', '26.2-fabric': '7d02eb5b090a0043c6effdd4ccd1eaab474a6dc0ff7cce93066f02bd0b3ef6f3'})
        self.assertEqual(self.config[f'target.{target}.buildcraft.sha256'], expected_sha[target])

    def test_264_neoforge_uses_client_renderer_registry(self):
        path = 'client/IronTanksClientEvents.java'
        current = self.java('26.4-neoforge', path)
        previous = self.java('26.3-neoforge', path)
        self.assertIn('registerRenderers(RegisterEvent event)', current)
        self.assertIn('ClientRegistries.BLOCK_ENTITY_RENDERER', current)
        self.assertIn('Registry.register(BuiltInClientRegistries.BLOCK_ENTITY_RENDERER', current)
        self.assertEqual(current.count('registerTankRenderer(IronTanksBlockEntities.'), 3)
        self.assertNotIn('EntityRenderersEvent.RegisterRenderers', current)
        self.assertIn('EntityRenderersEvent.RegisterRenderers', previous)

    def test_release_ci_and_toolchains_cover_new_targets(self):
        ci = (ROOT/'.github/workflows/ci.yml').read_text(encoding='utf-8')
        publish = (ROOT/'.github/workflows/publish.yml').read_text(encoding='utf-8')
        gradle26 = (ROOT/'builds/26.X/gradle/wrapper/gradle-wrapper.properties').read_text(encoding='utf-8')
        self.assertIn('gradle-9.8.1-bin.zip', gradle26)
        self.assertIn('distributionSha256Sum=dce76f55f8e251a3a1f130eb120f30b3d271de2b76c9b0729d316b5a1b6dc01f', gradle26)
        self.assertIn("id 'net.neoforged.moddev' version '2.0.148'",(ROOT/'builds/26.X/build.neoforge.gradle').read_text(encoding='utf-8'))
        self.assertIn("java: '25'", ci)
        self.assertIn("java: '25'", publish)
        self.assertIn('test_tank_parity.py', ci)
        self.assertIn('test_tank_parity.py', publish)
        for target in (t for t in TARGETS if t.startswith('26.') and t.endswith('neoforge')):
            self.assertIn('Publish '+target.split('-')[0]+' NeoForge', publish)
        for target in (t for t in TARGETS if t.endswith('fabric')):
            self.assertIn('Publish '+target.split('-')[0]+' Fabric', publish)
        self.assertEqual(publish.count('uses: Kira-NT/mc-publish@v3'), len(TARGETS))


if __name__ == '__main__':
    unittest.main()
