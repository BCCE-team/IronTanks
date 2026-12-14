#!/usr/bin/env python3
"""Repository-level verification for Iron Tanks Community Edition."""
from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path

from source_layout import ROOT, load_properties, materialize_target, target_ids, target_layout

from fabric_port_resources import load_resource_maps, validate_recipe_map
from neoforge_recipe_resources import validate_neoforge_recipes

ERRORS: list[str] = []

BLOCK_SPECS = {
    'COPPER_TANK': ('StackableTankBlock', 27, '4.0F', '2.0F'),
    'IRON_TANK': ('StackableTankBlock', 32, '5.0F', '3.0F'),
    'SILVER_TANK': ('StackableTankBlock', 43, '6.0F', '5.0F'),
    'GOLD_TANK': ('StackableTankBlock', 48, '7.0F', '4.0F'),
    'DIAMOND_TANK': ('StackableTankBlock', 64, '8.0F', '6.0F'),
    'OBSIDIAN_TANK': ('StackableTankBlock', 64, '50.0F', '1_200.0F'),
    'EMERALD_TANK': ('StackableTankBlock', 96, '8.0F', '6.0F'),
    'ALUMINIUM_TANK': ('StackableTankBlock', 96, '5.0F', '4.0F'),
    'STAINLESSSTEEL_TANK': ('StackableTankBlock', 128, '9.0F', '8.0F'),
    'TITANIUM_TANK': ('StackableTankBlock', 256, '10.0F', '10.0F'),
    'TUNGSTENSTEEL_TANK': ('StackableTankBlock', 512, '12.0F', '14.0F'),
    'VOID_TANK': ('VoidTankBlock', 8, '5.0F', '6.0F'),
    'CREATIVE_TANK': ('CreativeTankBlock', 1, None, None),
}

UPGRADE_SPECS = {
    'COPPER_IRON_UPGRADE': ('COPPER_TANK', 'IRON_TANK'),
    'COPPER_SILVER_UPGRADE': ('COPPER_TANK', 'SILVER_TANK'),
    'DIAMOND_OBSIDIAN_UPGRADE': ('DIAMOND_TANK', 'OBSIDIAN_TANK'),
    'GLASS_COPPER_UPGRADE': ('BCFactoryBlocks.TANK_BLOCK', 'COPPER_TANK'),
    'GLASS_IRON_UPGRADE': ('BCFactoryBlocks.TANK_BLOCK', 'IRON_TANK'),
    'GOLD_DIAMOND_UPGRADE': ('GOLD_TANK', 'DIAMOND_TANK'),
    'IRON_GOLD_UPGRADE': ('IRON_TANK', 'GOLD_TANK'),
    'SILVER_GOLD_UPGRADE': ('SILVER_TANK', 'GOLD_TANK'),
    'DIAMOND_EMERALD_UPGRADE': ('DIAMOND_TANK', 'EMERALD_TANK'),
    'DIAMOND_ALUMINIUM_UPGRADE': ('DIAMOND_TANK', 'ALUMINIUM_TANK'),
    'EMERALD_STAINLESSSTEEL_UPGRADE': ('EMERALD_TANK', 'STAINLESSSTEEL_TANK'),
    'ALUMINIUM_STAINLESSSTEEL_UPGRADE': ('ALUMINIUM_TANK', 'STAINLESSSTEEL_TANK'),
    'STAINLESSSTEEL_TITANIUM_UPGRADE': ('STAINLESSSTEEL_TANK', 'TITANIUM_TANK'),
    'TITANIUM_TUNGSTENSTEEL_UPGRADE': ('TITANIUM_TANK', 'TUNGSTENSTEEL_TANK'),
}


def fail(message: str) -> None:
    ERRORS.append(message)


def prop(props: dict[str, str], target: str, key: str) -> str:
    return props.get(f'target.{target}.{key}', props.get(f'common.{key}', '')).strip()


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except Exception as exc:
        fail(f'Invalid JSON {path.relative_to(ROOT)}: {exc}')
        return {}


def collect_recipe_tags(value) -> set[str]:
    tags: set[str] = set()
    if isinstance(value, dict):
        tag = value.get('tag')
        if isinstance(tag, str):
            tags.add(tag)
        for child in value.values():
            tags.update(collect_recipe_tags(child))
    elif isinstance(value, list):
        for child in value:
            tags.update(collect_recipe_tags(child))
    elif isinstance(value, str) and value.startswith('#'):
        tags.add(value[1:])
    return tags


def validate_recipe_tags(target: str, resources: Path) -> None:
    if target.endswith('-fabric'):
        mc = target.rsplit('-', 1)[0]
        try:
            recipes, tags = load_resource_maps(resources, mc)
            validate_recipe_map(recipes, tags, mc)
        except (ValueError, KeyError) as exc:
            fail(f'{target}: {exc}')
        return
    if target.startswith('26.') and target.endswith('-neoforge'):
        try:
            validate_neoforge_recipes(resources, target.rsplit('-', 1)[0])
        except (ValueError, KeyError) as exc:
            fail(f'{target}: {exc}')
        return
    modern = target.endswith(('neoforge', 'fabric'))
    recipe_dir = resources / ('data/irontanks/recipe' if modern else 'data/irontanks/recipes')
    recipes = sorted(recipe_dir.glob('*.json'))
    if len(recipes) != 30:
        fail(f'{target}: expected 30 active crafting recipes, found {len(recipes)}')
        return

    tags: set[str] = set()
    for recipe in recipes:
        tags.update(collect_recipe_tags(read_json(recipe)))

    if modern:
        leaked_forge = sorted(tag for tag in tags if tag.startswith('forge:'))
        if leaked_forge:
            fail(f'{target}: legacy Forge recipe tags leaked into NeoForge recipes: {leaked_forge}')
        obsolete_glass = sorted(tag for tag in tags if tag in {'c:glass', 'c:glass/colorless'})
        if obsolete_glass:
            fail(f'{target}: obsolete NeoForge glass tags remain: {obsolete_glass}')
        if target.endswith('-fabric'):
            # Fabric 26.3 ingredient codecs do not accept arrays of tag choices.
            # The alternative glass tags are moved into locally-owned item tags
            # with a vanilla fallback, so recipes remain valid without add-ons.
            for ingredient, tag_file, expected in (
                ('irontanks:compat/glass_blocks', 'glass_blocks',
                 {'#c:glass_blocks', '#c:glass_blocks/colorless', 'minecraft:glass'}),
                ('irontanks:compat/glass_panes', 'glass_panes',
                 {'#c:glass_panes', '#c:glass_panes/colorless', 'minecraft:glass_pane'}),
            ):
                if ingredient not in tags:
                    fail(f'{target}: expected compat recipe tag is missing: {ingredient}')
                definition = resources / 'data/irontanks/tags/item/compat' / f'{tag_file}.json'
                if not definition.is_file():
                    fail(f'{target}: missing Fabric compat tag definition: {definition.name}')
                    continue
                entries = read_json(definition).get('values', [])
                actual = {entry if isinstance(entry, str) else entry.get('id') for entry in entries}
                if not expected <= actual:
                    fail(f'{target}: Fabric compat tag {tag_file} lost its vanilla/common members')
        else:
            for required in (
                'c:glass_blocks', 'c:glass_blocks/colorless',
                'c:glass_panes', 'c:glass_panes/colorless',
            ):
                if required not in tags:
                    fail(f'{target}: expected common recipe tag is missing: {required}')
    else:
        leaked_common = sorted(tag for tag in tags if tag.startswith('c:'))
        if leaked_common:
            fail(f'{target}: NeoForge common tags leaked into Forge recipes: {leaked_common}')
        for required in (
            'forge:glass', 'forge:glass/colorless',
            'forge:glass_panes', 'forge:glass_panes/colorless',
        ):
            if required not in tags:
                fail(f'{target}: expected Forge recipe tag is missing: {required}')


def validate_common_resources() -> None:
    resources = ROOT / 'source-shared/src/main/resources/assets/irontanks'
    lang = resources / 'lang/en_us.json'
    guide = resources / 'guide/text/en_us.json'
    if not lang.is_file() or not guide.is_file():
        fail('Missing authoritative en_us localization/guide pack')
        return
    lang_data = read_json(lang)
    guide_data = read_json(guide)
    tank_ids = {name.lower() for name in BLOCK_SPECS}
    upgrade_ids = {name.lower() for name in UPGRADE_SPECS}
    required_names = {'block.irontanks.' + name for name in tank_ids}
    required_names.update('item.irontanks.' + name for name in upgrade_ids)
    required_names.update({'irontanks.tooltip.capacity', 'irontanks.tooltip.void_tank',
                           'irontanks.tooltip.creative_tank'})
    if not required_names <= lang_data.keys():
        fail(f'Missing item/block/tooltip translations: {sorted(required_names - lang_data.keys())}')
    expected_guide_keys = {'irontanks.guide.section.root'} | {
        f'irontanks.guide.{name}.body' for name in tank_ids
    }
    if {key for key in lang_data if key.startswith('irontanks.guide.')} != expected_guide_keys:
        fail('Expected one Iron Tanks category and one translated document per tank')
    if guide_data.get('format') != 1:
        fail('Guide text pack format must be 1')
    if set(guide_data.get('pages', {})) != {'irontanks/block/' + name for name in tank_ids}:
        fail('Legacy guide text pack must mirror the tank-only catalog')

    for base in (ROOT / 'source-shared', ROOT / 'source-families', ROOT / 'source-platforms', ROOT / 'version-src'):
        for path in base.rglob('src/main/resources/assets/irontanks/lang/*.json'):
            if path.name != 'en_us.json':
                fail(f'Non-English locale leaked into main ITCE source: {path.relative_to(ROOT)}')
        for path in base.rglob('src/main/resources/assets/irontanks/guide/text/*.json'):
            if path.name != 'en_us.json':
                fail(f'Non-English guide pack leaked into main ITCE source: {path.relative_to(ROOT)}')


def validate_target(target: str, props: dict[str, str]) -> None:
    output = ROOT / 'build' / 'verify-effective' / target
    materialize_target(target, output, props)
    java_root = output / 'src/main/java'
    resources = output / 'src/main/resources'
    java_paths = sorted(java_root.rglob('*.java'))
    java_text = '\n'.join(path.read_text(encoding='utf-8') for path in java_paths)

    expected_java = 15 if target.endswith('-fabric') else 14
    if len(java_paths) != expected_java:
        fail(f'{target}: expected {expected_java} Java sources, found {len(java_paths)}')
    if 'ct.buildcraft.' in java_text:
        fail(f'{target}: obsolete ct.buildcraft namespace remains')
    if re.search(r'buildcraft\.api\.(?!v2(?:\.|$))', java_text):
        fail(f'{target}: legacy BuildCraft API reference remains')
    if 'buildcraft.lib.internal.' in java_text:
        fail(f'{target}: addon reaches into BuildCraft internal implementation packages')
    for forbidden in ('java.lang.reflect', 'IronTanksTankMenu', 'IronTanksTankScreen', 'IronTanksRuntimeCompat'):
        if forbidden in java_text:
            fail(f'{target}: obsolete compatibility/UI code remains: {forbidden}')

    for required in (
        'new RenderTank(context)', 'newTank.balanceTankFluids()', 'FluidAction.SIMULATE',
        'TRANSFER_PER_TICK = 80', 'BUILDCRAFT_TAB.addItemProvider', 'IronTanksGuide.register()',
        'BuildCraftContent.addon(IronTanks.MODID)', 'GuidePages.textKey',
    ):
        if required not in java_text:
            fail(f'{target}: missing required port behavior {required!r}')
    if target in ('1.21.11-neoforge', '26.1.2-neoforge', '26.2-neoforge', '26.3-neoforge', '26.4-neoforge'):
        if 'Capabilities.Fluid.BLOCK' not in java_text or 'TransferInterop.exportFluids' not in java_text:
            fail(f'{target}: NeoForge resource fluid capability bridge is missing')
        if 'EventBusSubscriber.Bus.MOD' in java_text or 'bus = EventBusSubscriber.Bus.MOD' in java_text:
            fail(f'{target}: removed NeoForge 21.11 EventBusSubscriber bus selector remains')
        if '@EventBusSubscriber(modid = IronTanks.MODID, value = Dist.CLIENT)' not in java_text:
            fail(f'{target}: client mod event subscriber is not using the NeoForge 21.11 annotation shape')
    elif target.endswith('fabric'):
        if 'FabricStorageLookups.registerAddonType(' not in java_text:
            fail(f'{target}: Fabric native fluid lookup registration is missing')
        if 'import net.neoforged.' in java_text or 'Capabilities.Fluid.BLOCK' in java_text:
            fail(f'{target}: NeoForge dependency leaked into Fabric sources')
        if 'net.fabricmc.api.ClientModInitializer' not in java_text:
            fail(f'{target}: Fabric client entrypoint is missing')
    elif target.endswith('neoforge'):
        if 'Capabilities.FluidHandler.BLOCK'  not in java_text:
            fail(f'{target}: NeoForge fluid capability registration is missing')
        if '@EventBusSubscriber(modid = IronTanks.MODID, bus = EventBusSubscriber.Bus.MOD, value = Dist.CLIENT)' not in java_text:
            fail(f'{target}: legacy NeoForge client events must remain explicitly subscribed to the MOD bus')

    blocks_path = java_root / 'com/indemnity83/irontanks/common/registry/IronTanksBlocks.java'
    items_path = java_root / 'com/indemnity83/irontanks/common/registry/IronTanksItems.java'
    blocks = blocks_path.read_text(encoding='utf-8')
    items = items_path.read_text(encoding='utf-8')
    for field, (class_name, capacity, hardness, resistance) in BLOCK_SPECS.items():
        if target.endswith('neoforge'):
            if field == 'CREATIVE_TANK':
                pattern = rf'{field}\s*=\s*registerTank\("creative_tank",\s*properties\s*->\s*new\s+{class_name}\({capacity},\s*properties\)\)'
            else:
                pattern = rf'{field}\s*=\s*registerTank\("[a-z_]+",\s*properties\s*->\s*new\s+{class_name}\({capacity},\s*{re.escape(hardness)},\s*{re.escape(resistance)},\s*properties\)\)'
        elif target.endswith('fabric'):
            if field == 'CREATIVE_TANK':
                pattern = rf'{field}\s*=\s*registerTank\("creative_tank",\s*\(\)\s*->\s*new\s+{class_name}\({capacity}\)\)'
            else:
                pattern = rf'{field}\s*=\s*registerTank\("[a-z_]+",\s*\(\)\s*->\s*new\s+{class_name}\({capacity},\s*{re.escape(hardness)},\s*{re.escape(resistance)}\)\)'
        elif field == 'CREATIVE_TANK':
            pattern = rf'{field}\s*=\s*BLOCKS\.register\("creative_tank",\s*\(\)\s*->\s*new\s+{class_name}\({capacity}\)\)'
        else:
            pattern = rf'{field}\s*=\s*BLOCKS\.register\("[a-z_]+",\s*\(\)\s*->\s*new\s+{class_name}\({capacity},\s*{re.escape(hardness)},\s*{re.escape(resistance)}\)\)'
        if not re.search(pattern, blocks):
            fail(f'{target}: tank spec changed or missing for {field}')
    for field, (source, dest) in UPGRADE_SPECS.items():
        if source.startswith('BCFactoryBlocks.'):
            source_expr = re.escape(source)
        else:
            source_expr = rf'IronTanksBlocks\.{source}'
        dest_expr = rf'IronTanksBlocks\.{dest}'
        pattern = rf'{field}\s*=\s*upgrade\("[a-z_]+",\s*{source_expr},\s*{dest_expr}\)'
        if not re.search(pattern, items):
            fail(f'{target}: upgrade graph changed or missing for {field}')

    pack = read_json(resources / 'pack.mcmeta').get('pack', {})
    expected_pack = (
        float(prop(props, target, 'pack.format')),
        float(prop(props, target, 'pack.resource_format')),
        float(prop(props, target, 'pack.data_format')),
    )
    if target in ('1.20.1-fabric', '1.21.1-fabric'):
        actual_pack = (pack.get('pack_format'),)
        expected_pack = (expected_pack[0],)
    elif target.endswith('fabric'):
        actual_pack = (pack.get('pack_format'), pack.get('min_format'), pack.get('max_format'))
        expected_pack = (expected_pack[0], expected_pack[1], expected_pack[1])
    else:
        actual_pack = (
            pack.get('pack_format'), pack.get('forge:resource_pack_format'), float(pack.get('forge:data_pack_format'))
        )
    if actual_pack != expected_pack:
        fail(f'{target}: pack formats {actual_pack} != {expected_pack}')

    validate_recipe_tags(target, resources)

    if target in ('1.21.11-neoforge', '26.1.2-neoforge', '26.2-neoforge', '26.3-neoforge', '26.3-fabric', '26.4-neoforge', '26.4-fabric', '1.21.11-fabric', '26.1.2-fabric', '26.2-fabric'):
        legacy_models = {path.stem for path in (resources / 'assets/irontanks/models/item').glob('*.json')}
        client_items = {path.stem for path in (resources / 'assets/irontanks/items').glob('*.json')}
        if client_items != legacy_models:
            fail(f'{target}: client item definitions do not cover all item models')
        for recipe in (resources / 'data/irontanks/recipe').glob('*.json'):
            recipe_data = read_json(recipe)
            # NeoForge loading conditions legitimately use a "tag" field;
            # only the actual shaped-crafting ingredients use the string codec.
            def valid_string_ingredient(ingredient):
                if isinstance(ingredient, str):
                    return True
                # 1.21.11 NeoForge still accepts arrays of string alternatives.
                return (target == '1.21.11-neoforge' and isinstance(ingredient, list)
                        and bool(ingredient) and all(isinstance(v, str) for v in ingredient))
            if any(not valid_string_ingredient(ingredient) for ingredient in recipe_data.get('key', {}).values()):
                fail(f'{target}: legacy ingredient object remains in {recipe.relative_to(output)}')

    loader = target.rsplit('-', 1)[1]
    metadata_rel = 'fabric.mod.json' if loader == 'fabric' else ('META-INF/neoforge.mods.toml' if loader == 'neoforge' else 'META-INF/mods.toml')
    metadata_path = resources / metadata_rel
    if not metadata_path.is_file():
        fail(f'{target}: missing {metadata_rel}')
        return
    metadata = metadata_path.read_text(encoding='utf-8')
    if loader == 'fabric':
        data = read_json(metadata_path)
        expected_version = f"{prop(props, target, 'mod.version')}+{target.replace('-', '+')}"
        if data.get('id') != 'irontanks' or data.get('version') != '${version}':
            fail(f'{target}: invalid Fabric addon mod metadata')
        depends = data.get('depends', {})
        if depends.get('minecraft') != prop(props, target, 'deps.minecraft') or depends.get('buildcraftlib') != prop(props, target, 'buildcraft.version_range'):
            fail(f'{target}: Fabric metadata does not match target Minecraft/BCCE configuration')
        for mod_id in ('buildcraftlib', 'buildcraftcore', 'buildcraftfactory', 'fabricloader', 'fabric-api'):
            if mod_id not in depends:
                fail(f'{target}: missing Fabric dependency {mod_id}')
        if data.get('entrypoints', {}).get('main') != ['com.indemnity83.irontanks.IronTanks']:
            fail(f'{target}: wrong Fabric initializer')
        if data.get('entrypoints', {}).get('client') != ['com.indemnity83.irontanks.client.IronTanksClient']:
            fail(f'{target}: wrong Fabric client initializer')
        if 'net.neoforged' in metadata:
            fail(f'{target}: NeoForge metadata leaked into Fabric')
        return
    values = {
        'mod_id': prop(props, target, 'mod.id'),
        'mod_name': prop(props, target, 'mod.name'),
        'mod_version': f"{prop(props, target, 'mod.version')}+{target.replace('-', '+')}",
        'mod_license': prop(props, target, 'mod.license'),
        'mod_authors': prop(props, target, 'mod.authors'),
        'mod_description': prop(props, target, 'mod.description'),
        'loader_version_range': prop(props, target, 'loader.version_range'),
        'minecraft_version_range': prop(props, target, 'minecraft.version_range'),
        'buildcraft_version_range': prop(props, target, 'buildcraft.version_range'),
        'forge_version_range': prop(props, target, 'forge.version_range'),
        'neo_version_range': prop(props, target, 'neoforge.version_range'),
    }
    expanded = metadata
    for key, value in values.items():
        expanded = expanded.replace('${' + key + '}', value)
    unresolved = sorted(set(re.findall(r'\$\{([^}]+)\}', expanded)))
    if unresolved:
        fail(f'{target}: unresolved metadata placeholders: {unresolved}')
    else:
        try:
            tomllib.loads(expanded)
        except tomllib.TOMLDecodeError as exc:
            fail(f'{target}: expanded metadata is invalid TOML: {exc}')
    for mod_id in ('buildcraftlib', 'buildcraftcore', 'buildcraftfactory'):
        if f'modId="{mod_id}"' not in metadata:
            fail(f'{target}: missing mandatory dependency on {mod_id}')


def validate_build_files() -> None:
    for relative in ('builds/legacy/build.forge.gradle', 'build-logic/neoforge-target.gradle'):
        text = (ROOT / relative).read_text(encoding='utf-8')
        for token in (
            "providers.gradleProperty('pythonExecutable')", 'sourceLayoutScript', 'prepareEffectiveSource',
            "requiredProperty('deps.buildcraft.modrinth_project')", "requiredProperty('buildcraft.version')",
            'maven.modrinth', "tasks.register('buildAndCollect'",
        ):
            if token not in text:
                fail(f'{relative}: missing build architecture token {token!r}')
        for forbidden in ('bcce_dependency_mode', 'buildcraft.local_jar', 'localBuildCraftJar'):
            if forbidden in text:
                fail(f'{relative}: obsolete local BCCE dependency token remains: {forbidden!r}')
    forge = (ROOT / 'builds/legacy/build.forge.gradle').read_text(encoding='utf-8')
    if 'implementation fg.deobf(buildCraftCoordinate)' not in forge:
        fail('Forge BCCE Maven dependency is not deobfuscated')
    fabric = (ROOT / 'build-logic/fabric-target.gradle').read_text(encoding='utf-8')
    for token in ('sourceLayoutScript', 'prepareEffectiveSource', 'stageIronTanksLocalizations',
                  "includeGroup 'bcce.github.release'", "requiredProperty('buildcraft.sha256')",
                  "metadataSources { artifact() }", 'implementation bcceCoordinate',
                  'verifyBCCEFabricArtifact', 'SHA-256',
                  "tasks.register('buildAndCollect'"):
        if token not in fabric:
            fail(f'Fabric build logic missing {token!r}')
    neo = (ROOT / 'build-logic/neoforge-target.gradle').read_text(encoding='utf-8')
    for forbidden in ('irontanksBCCE263FabricJar', 'IRONTANKS_BCCE_FABRIC_JAR', 'modImplementation files(bcceJar)'):
        if forbidden in fabric:
            fail(f'Fabric build logic must not require local BCCE JAR: {forbidden}')
    if 'implementation buildCraftCoordinate' not in neo:
        fail('NeoForge BCCE Maven dependency is not configured as implementation')
    if "createMinecraftArtifacts" not in neo or 'dependsOn prepareEffectiveSource' not in neo:
        fail('NeoForge Minecraft artifact creation is not ordered after source materialization')
    for root in ('builds/modern', 'builds/26.X'):
        script = (ROOT / root / 'build.neoforge.gradle').read_text(encoding='utf-8')
        if "build-logic/neoforge-target.gradle" not in script:
            fail(f'{root}: shared NeoForge build implementation not applied')


def main() -> None:
    # Parse every maintained JSON file, excluding generated build output.
    for base in (ROOT / 'source-shared', ROOT / 'source-families', ROOT / 'source-platforms', ROOT / 'version-src'):
        for path in base.rglob('*.json'):
            read_json(path)

    props = load_properties()
    if prop(props, '1.19.2-forge', 'mod.license') != 'MIT':
        fail('ITCE must preserve the original MIT license')
    if prop(props, '26.3-fabric', 'buildcraft.sha256') != '38b3ebdb7bf0b1f2b145fd82ce23604c123d0c5e5e1e50b8206b81a6e888ae51':
        fail('Fabric 26.3 BCCE GitHub Release artifact must be pinned to its published SHA-256')
    for target, digest in (
        ('26.4-fabric', '4f52258688bfd2a811979d16b59fffc96f7bf49120dbabc0ccd0971cd04980f9'),
        ('26.4-neoforge', '275fc4187b3077b3a09c1fa14de8852c605b18f85ccabc03965ab79b0ca73b75'),
    ):
        if prop(props, target, 'buildcraft.sha256') != digest:
            fail(f'{target}: BCCE GitHub Release artifact SHA-256 mismatch')
    for target, digest in {'1.20.1-fabric': '443f3f6f072620a801a21f013bcc5522ff0afebcd0de472efcf5846372a1f0ec', '1.21.1-fabric': '2b112e06bc8f7fda27a74d86c15898ad0cf9118819283fb2ccda31b530e748d4', '1.21.11-fabric': '755e0c6d79e3bbffcdc34f7b968d62c7866ef97402651de41cab27b986a46c8a', '26.1.2-fabric': 'fd8fab9abd48032399d85639abffb7554878f5a9dc5b3ebaf363c42709146bd4', '26.2-fabric': '7d02eb5b090a0043c6effdd4ccd1eaab474a6dc0ff7cce93066f02bd0b3ef6f3'}.items():
        if prop(props, target, 'buildcraft.sha256') != digest:
            fail(f'{target}: incorrect BCCE SHA-256 pin')
    if prop(props, '1.19.2-forge', 'deps.buildcraft.modrinth_project') != 'z3Aj5eOl':
        fail('BCCE Modrinth Maven project ID must remain pinned to z3Aj5eOl')
    for target in target_ids(props):
        pinned = '8.0.34' if (target.startswith('26.4-') or target.endswith('-fabric') and target != '26.3-fabric') else ('8.0.30' if target.endswith('fabric') else '8.0.26')
        expected = f'{pinned}+{target.replace("-", "+")}'
        if prop(props, target, 'buildcraft.version') != expected:
            fail(f'{target}: BCCE Maven version must be pinned to {expected}')
        min_version = f'>={pinned}' if target.endswith('fabric') else ('[8.0.34,)' if target.startswith('26.4-') else '[8.0.24,)')
        if prop(props, target, 'buildcraft.version_range') != min_version:
            fail(f'{target}: incorrect minimum BCCE version; expected {min_version}')

    validate_common_resources()
    validate_build_files()
    for target in target_ids(props):
        validate_target(target, props)

    if ERRORS:
        for error in ERRORS:
            print(f'ERROR: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(f'Iron Tanks port verification OK: {len(target_ids(props))} targets, layered source tree, API2 behavior preserved')


if __name__ == '__main__':
    main()
