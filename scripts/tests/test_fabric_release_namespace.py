"""Protect modpack installs from accidentally publishing the development JAR."""
from io import BytesIO
from pathlib import Path
import sys
import unittest
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from verify_fabric_release_jar import ReleaseJarError, check_minecraft_namespace

CLASS = 'com/indemnity83/irontanks/common/block/TankBlock.class'


class FabricReleaseNamespaceTests(unittest.TestCase):
    def validate(self, minecraft, reference):
        file = BytesIO()
        with ZipFile(file, 'w') as archive:
            archive.writestr(CLASS, reference)
        with ZipFile(file) as archive:
            check_minecraft_namespace(archive, minecraft)

    def test_pre_26_requires_remapped_references(self):
        for version in ('1.20.1', '1.21.1', '1.21.11'):
            self.validate(version, b'Lnet/minecraft/class_1937;')
            with self.assertRaisesRegex(ReleaseJarError, 'remapJar'):
                self.validate(version, b'Lnet/minecraft/world/level/Level;')
            with self.assertRaisesRegex(ReleaseJarError, 'No intermediary'):
                self.validate(version, b'Lsome/other/class;')

    def test_26_releases_allow_named_references(self):
        self.validate('26.4.1', b'Lnet/minecraft/world/level/Level;')
