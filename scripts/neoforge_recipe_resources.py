"""Validate the strict 26.X NeoForge recipe codec and material guards.

NeoForge evaluates neoforge:conditions before parsing registry entries. The
condition names/fields below match TagEmptyCondition, NotCondition and the
boolean combinators. Translate them only for the existing exhaustive offline
material-availability validator; the shipped JSON uses native NeoForge codecs.
"""
from __future__ import annotations

import copy
from pathlib import Path

from fabric_port_resources import load_resource_maps, validate_recipe_map


def to_fabric_condition(condition):
    kind = condition.get('type')
    if kind == 'neoforge:not' and set(condition) == {'type', 'value'}:
        child = condition['value']
        if (isinstance(child, dict) and child.get('type') == 'neoforge:tag_empty'
                and set(child) == {'type', 'tag'} and isinstance(child['tag'], str)):
            return {'condition': 'fabric:tags_populated', 'registry': 'minecraft:item',
                    'values': [child['tag']]}
    if kind in ('neoforge:and', 'neoforge:or') and set(condition) == {'type', 'values'}:
        if not isinstance(condition['values'], list) or not condition['values']:
            raise ValueError(f'Unsupported NeoForge condition {condition!r}')
        return {'condition': kind.replace('neoforge:', 'fabric:'),
                'values': [to_fabric_condition(c) for c in condition['values']]}
    raise ValueError(f'Unsupported NeoForge condition {condition!r}')


def neoforge_to_fabric(recipe):
    data = copy.deepcopy(recipe)
    if 'fabric:load_conditions' in data:
        raise ValueError('Fabric recipe conditions leaked into NeoForge resources')
    conditions = data.pop('neoforge:conditions', [])
    if conditions:
        data['fabric:load_conditions'] = [to_fabric_condition(c) for c in conditions]
    return data


def validate_neoforge_recipes(resources: Path, minecraft: str):
    recipes, tags = load_resource_maps(resources, minecraft)
    validate_recipe_map({name: neoforge_to_fabric(recipe) for name, recipe in recipes.items()},
                        tags, minecraft)
    return recipes, tags
