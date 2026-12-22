"""Recipe codec and resource layout policy for all seven Fabric targets."""
from __future__ import annotations

import copy
import json
from itertools import product
from pathlib import Path

FABRIC_VERSIONS = ('1.20.1', '1.21.1', '1.21.11', '26.1.2', '26.2', '26.3', '26.4.1')
OPTIONAL = {'silver', 'aluminum', 'aluminium', 'stainless_steel', 'stainlesssteel', 'steel',
            'titanium', 'tungsten_steel', 'tungstensteel', 'tungsten'}


def recipe_directory(mc):
    return 'recipes' if mc == '1.20.1' else 'recipe'


def item_tag_directory(mc):
    return 'items' if mc == '1.20.1' else 'item'


def uses_object_ingredients(mc):
    return mc in ('1.20.1', '1.21.1')


def string_ingredient(value):
    if isinstance(value, str):
        return value
    if isinstance(value, dict) and set(value) == {'tag'}:
        return '#' + value['tag']
    if isinstance(value, dict) and set(value) == {'item'}:
        return value['item']
    raise ValueError(f'Unsupported Fabric ingredient {value!r}')


def result_id(recipe):
    return recipe['result'].get('id', recipe['result'].get('item'))


def flat_alias(tag):
    if tag.startswith('c:ingots/'):
        return 'c:' + tag.split('/', 1)[1] + '_ingots'
    if tag.startswith('c:gems/'):
        return 'c:' + tag.split('/', 1)[1] + '_gems'
    if tag == 'c:dusts/redstone':
        return 'c:redstone_dusts'
    if tag == 'c:dyes/black':
        return 'c:black_dyes'
    if tag == 'c:glass_blocks/colorless':
        return 'c:glass_blocks'
    if tag == 'c:glass_panes/colorless':
        return 'c:glass_panes'
    return tag


def condition_for(tags):
    tags = list(dict.fromkeys(tags))
    conditions = [{'condition': 'fabric:tags_populated', 'registry': 'minecraft:item', 'values': [tag]}
                  for tag in tags]
    return conditions[0] if len(conditions) == 1 else {'condition': 'fabric:or', 'values': conditions}


def legacy_condition(condition):
    kind = condition['condition']
    if kind == 'fabric:tags_populated':
        values = condition['values']
        branches = [condition_for([tag, flat_alias(tag)]) for tag in values]
        return branches[0] if len(branches) == 1 else {'condition': 'fabric:and', 'values': branches}
    if kind in ('fabric:and', 'fabric:or'):
        return {'condition': kind, 'values': [legacy_condition(c) for c in condition['values']]}
    raise ValueError(f'Unexpected recipe condition {kind}')


def convert_resources(recipes, tags, mc):
    """Derive old codecs from the canonical 26.X Fabric recipes; no balance changes."""
    recipes, tags = copy.deepcopy(recipes), copy.deepcopy(tags)
    if mc == '1.20.1':
        for definition in tags.values():
            values = definition['values']
            for entry in list(values):
                if isinstance(entry, dict) and entry['id'].startswith('#c:'):
                    alias = {'id': '#' + flat_alias(entry['id'][1:]), 'required': False}
                    if alias not in values:
                        values.append(alias)
        for metal in ('silver', 'titanium'):
            tag = 'c:ingots/' + metal
            tags['ingots/' + metal] = {'replace': False, 'values': [
                {'id': '#' + name, 'required': False} for name in (tag, flat_alias(tag))]}
        for recipe in recipes.values():
            for key, value in recipe['key'].items():
                if value in ('#c:ingots/silver', '#c:ingots/titanium'):
                    recipe['key'][key] = value.replace('#c:', '#irontanks:compat/')
            if 'fabric:load_conditions' in recipe:
                recipe['fabric:load_conditions'] = [legacy_condition(c) for c in recipe['fabric:load_conditions']]
    if uses_object_ingredients(mc):
        for recipe in recipes.values():
            recipe['key'] = {key: {'tag': value[1:]} if value.startswith('#') else {'item': value}
                             for key, value in recipe['key'].items()}
            if mc == '1.20.1':
                recipe['result']['item'] = recipe['result'].pop('id')
    return recipes, tags


def is_optional(tag):
    return tag.startswith('c:ingots/') and tag.split('/', 1)[1] in OPTIONAL or (
        tag.startswith('c:') and tag.endswith('_ingots') and tag[2:-7] in OPTIONAL)


def passes(condition, available):
    kind = condition['condition']
    if kind == 'fabric:tags_populated':
        if condition.get('registry', 'minecraft:item') != 'minecraft:item':
            raise ValueError('Recipe condition must use item registry')
        return all(tag in available for tag in condition['values'])
    if kind == 'fabric:or':
        return any(passes(c, available) for c in condition['values'])
    if kind == 'fabric:and':
        return all(passes(c, available) for c in condition['values'])
    raise ValueError(f'Unknown condition {kind}')


def requirement_for(value, tags):
    ingredient = string_ingredient(value)
    if ingredient.startswith('#irontanks:compat/'):
        name = ingredient.split('compat/', 1)[1]
        if name not in tags:
            raise ValueError('Undefined tag: ' + name)
        members = tags[name]['values']
        if not members:
            raise ValueError('Empty tag: ' + name)
        if any(isinstance(v, str) and v.startswith('minecraft:') for v in members):
            return None
        options = {v['id'][1:] for v in members if isinstance(v, dict) and v['id'].startswith('#')}
        if not options or not all(is_optional(tag) for tag in options):
            raise ValueError('Unsupported optional compat tag ' + name)
        return options
    if ingredient.startswith('#') and is_optional(ingredient[1:]):
        return {ingredient[1:]}
    return None


def validate_recipe_map(recipes, tags, mc):
    if len(recipes) != 30:
        raise ValueError(f'{mc}: expected 30 recipes, found {len(recipes)}')
    for name, recipe in recipes.items():
        try:
            if recipe['type'] != 'minecraft:crafting_shaped':
                raise ValueError('Unexpected recipe type')
            pattern, key = recipe['pattern'], recipe['key']
            if not pattern or any(len(row) != len(pattern[0]) for row in pattern):
                raise ValueError('Invalid pattern')
            if set(''.join(pattern)) - {' '} != set(key):
                raise ValueError('Pattern/key mismatch')
            if not all(isinstance(v, dict if uses_object_ingredients(mc) else str) for v in key.values()):
                raise ValueError('Incorrect recipe ingredient codec')
            if ('item' if mc == '1.20.1' else 'id') not in recipe['result']:
                raise ValueError('Incorrect result codec')
            requirements = [r for value in key.values() if (r := requirement_for(value, tags)) is not None]
            # Enumerate exactly the relevant material alternatives (including mixed upgrades).
            names = sorted(set().union(*requirements))
            for bits in product((False, True), repeat=len(names)):
                available = {tag for tag, bit in zip(names, bits) if bit}
                actual = all(passes(c, available) for c in recipe.get('fabric:load_conditions', []))
                expected = all(available & choices for choices in requirements)
                if actual != expected:
                    raise ValueError(f'Guard mismatch for available tags {sorted(available)}')
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f'{mc}: {name}: {exc}') from exc
    for name, definition in tags.items():
        if not definition.get('values'):
            raise ValueError(f'{mc}: empty tag {name}')
        for entry in definition['values']:
            if isinstance(entry, dict) and (entry.get('required') is not False or not entry.get('id', '').startswith('#c:')):
                raise ValueError(f'{mc}: unsafe optional tag entry {name}: {entry}')
            if isinstance(entry, str) and not entry.startswith('minecraft:'):
                raise ValueError(f'{mc}: unexpected vanilla fallback {name}: {entry}')


def load_resource_maps(resources: Path, mc):
    recipe_root = resources / 'data/irontanks' / recipe_directory(mc)
    tag_root = resources / 'data/irontanks/tags' / item_tag_directory(mc) / 'compat'
    recipes = {p.stem: json.loads(p.read_text('utf-8')) for p in recipe_root.glob('*.json')}
    tags = {p.relative_to(tag_root).with_suffix('').as_posix(): json.loads(p.read_text('utf-8'))
            for p in tag_root.rglob('*.json')}
    return recipes, tags
