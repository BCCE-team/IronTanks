#!/usr/bin/env python3
"""Verify packaged Fabric metadata, resource codecs and conditional recipe parity."""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from fabric_port_resources import FABRIC_VERSIONS, recipe_directory, item_tag_directory, validate_recipe_map


class ReleaseJarError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise ReleaseJarError(message)


def check_minecraft_namespace(jar: ZipFile, minecraft: str) -> None:
    """Check the bytecode rather than trusting a release filename or mod version."""
    if not minecraft.startswith(('1.20.', '1.21.')):
        return  # Starting with 26.X, named Minecraft classes are the production namespace.
    package = 'com/indemnity83/irontanks/'
    intermediary = re.compile(rb'net/minecraft/class_\d+')
    named = re.compile(rb'net/minecraft/(?:world|client|core|resources|network|nbt)/')
    mapped_references = False
    for member in jar.namelist():
        if member.startswith(package) and member.endswith('.class'):
            bytecode = jar.read(member)
            check(not named.search(bytecode), f'Named Minecraft reference in {member}; use remapJar, not the dev JAR')
            mapped_references |= bool(intermediary.search(bytecode))
    check(mapped_references, 'No intermediary Minecraft classes found in Iron Tanks bytecode')


def validate(jar_path: Path, version: str, minecraft: str = '26.3') -> int:
    check(jar_path.is_file(), f'Fabric release JAR does not exist: {jar_path}')
    try:
        with ZipFile(jar_path) as jar:
            entries = jar.namelist()
            check(len(set(entries)) == len(entries), 'Duplicate JAR entries detected')
            check(jar.testzip() is None, 'Corrupt JAR member')
            meta = json.loads(jar.read('fabric.mod.json'))
            check(meta.get('id') == 'irontanks', 'Wrong mod ID')
            check(meta.get('version') == f'{version}+{minecraft}+fabric', 'Wrong release version')
            deps = meta['depends']
            check(deps.get('minecraft') == minecraft, 'Wrong Minecraft dependency')
            expected_java = '17' if minecraft == '1.20.1' else '21' if minecraft.startswith('1.21.') else '25'
            check(deps.get('java') == '>=' + expected_java, 'Wrong Java dependency')
            for mod in ('buildcraftlib', 'buildcraftcore', 'buildcraftfactory', 'fabric-api', 'fabricloader'):
                check(mod in deps, 'Missing dependency: ' + mod)
            check(isinstance(meta.get('entrypoints', {}).get('main'), list), 'Missing main entrypoint')
            check(isinstance(meta.get('entrypoints', {}).get('client'), list), 'Missing client entrypoint')
            check_minecraft_namespace(jar, minecraft)
            rr = 'data/irontanks/' + recipe_directory(minecraft) + '/'
            tr = 'data/irontanks/tags/' + item_tag_directory(minecraft) + '/compat/'
            recipes = {Path(p).stem: json.loads(jar.read(p)) for p in entries if p.startswith(rr) and p.endswith('.json')}
            tags = {p[len(tr):-5]: json.loads(jar.read(p)) for p in entries if p.startswith(tr) and p.endswith('.json')}
            validate_recipe_map(recipes, tags, minecraft)
            print(f'Fabric release JAR OK: {jar_path.name}; {len(recipes)} recipes; {len(tags)} compatibility tags')
            return 0
    except (BadZipFile, KeyError, TypeError, ValueError) as exc:
        raise ReleaseJarError(str(exc)) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jar', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--minecraft', choices=FABRIC_VERSIONS, default='26.3')
    args = parser.parse_args(argv)
    try:
        return validate(args.jar, args.version, args.minecraft)
    except ReleaseJarError as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
