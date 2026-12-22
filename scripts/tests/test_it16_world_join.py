"""Regression tests for the real-client IT16 orchestrator (no game downloads)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import socket
import struct
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'scripts'))
from source_layout import load_properties, target_ids, target_layout

spec = importlib.util.spec_from_file_location('irontanks_it16', ROOT / 'scripts/ci-it16-world-join.py')
it16 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(it16)


class MatrixTests(unittest.TestCase):
    def test_every_supported_target_in_matrix_exactly_once(self):
        rows = it16.matrix()['include']
        self.assertEqual(len(rows), len(target_ids()))
        self.assertEqual({row['target'] for row in rows}, set(target_ids()))
        for row in rows:
            self.assertEqual(row['generation'], target_layout(row['target']).generation)
            self.assertIn(load_properties()[f"target.{row['target']}.java.version"], row['java'].splitlines())

    def test_mixed_java_toolchains(self):
        rows = {row['target']: row for row in it16.matrix()['include']}
        self.assertEqual(rows['1.20.1-fabric']['java'], '17')
        self.assertEqual(rows['1.21.1-fabric']['java'], '21\n25')
        for loader in ('neoforge', 'fabric'):
            self.assertEqual(rows[f'26.4.1-{loader}']['java'], '25')
            self.assertNotIn(f'26.4-{loader}', rows)

    def test_workflow_uses_real_blocking_matrix_and_uploads_diagnostics(self):
        ci = (ROOT / '.github/workflows/ci.yml').read_text('utf-8')
        job = ci.split('\n  it16:\n', 1)[1]
        self.assertIn('matrix: ${{ fromJSON(needs.validate.outputs.it16_matrix) }}', job)
        self.assertIn('python scripts/ci-it16-world-join.py --target "$STONECUTTER_TARGET"', job)
        self.assertIn('test_it16_world_join.py', ci)
        self.assertIn('26.3-*|26.4.1-*', job)
        self.assertIn('if: always()', job)
        self.assertIn('/result.json', job)
        self.assertIn('/client/crash-reports/**', job)
        self.assertNotIn('continue-on-error', job)
        self.assertNotIn('|| true', job)

    def test_gradle_runs_are_opt_in_and_split(self):
        for path in ('builds/legacy/build.forge.gradle', 'build-logic/neoforge-target.gradle',
                     'build-logic/fabric-target.gradle'):
            with self.subTest(path=path):
                script = (ROOT / path).read_text('utf-8')
                self.assertIn("gradleProperty('ci_world_join')", script)
                self.assertIn('getOrElse(false)', script)
                self.assertIn('run/it16/${buildGeneration}/${targetName}', script)
                self.assertIn("new File(ciWorldJoinRoot, 'client')", script)
                self.assertIn("new File(ciWorldJoinRoot, 'server')", script)
                self.assertIn('--quickPlayMultiplayer', script)
                self.assertIn('IT16_Tester', script)
                self.assertIn('127.0.0.1:', script)
        forge = (ROOT / 'builds/legacy/build.forge.gradle').read_text('utf-8')
        self.assertIn("minecraftVersion == '1.19.2'", forge)
        self.assertIn("args '--server', '127.0.0.1', '--port'", forge)


    def test_modern_loom_uses_the_harness_display_instead_of_nested_xvfb(self):
        script = (ROOT / 'build-logic/fabric-target.gradle').read_text('utf-8')
        guard = script.split('if (ciWorldJoin && !legacyFabric) {', 1)[1].split('dependencies {', 1)[0]
        self.assertIn("tasks.withType(JavaExec).configureEach", guard)
        self.assertIn("if (task.name == 'runClient')", guard)
        self.assertEqual(script.count('getUseXvfb().set(false)'), 1)
        self.assertIn('task.getUseXvfb().set(false)', guard)

    def test_renderpearl_cpu_vulkan_is_explicit_only_for_modern_it16_clients(self):
        for path, argument in (('build-logic/fabric-target.gradle', 'vmArg'),
                               ('build-logic/neoforge-target.gradle', 'jvmArgument')):
            with self.subTest(path=path):
                script = (ROOT / path).read_text('utf-8')
                client = script.split('        client {', 1)[1].split('        server {', 1)[0]
                it16_client = client.split('if (ciWorldJoin) {', 1)[1]
                modern = it16_client.split("if (minecraftVersion.startsWith('26.3') || minecraftVersion.startsWith('26.4')) {", 1)[1].split('}', 1)[0]
                self.assertIn(f"{argument} '-Drenderpearl.vulkan.allowcpudevice=true'", modern)
                self.assertEqual(script.count('renderpearl.vulkan.allowcpudevice'), 1)

    def test_both_joins_require_a_visible_window_before_world_probe(self):
        source = (ROOT / 'scripts/ci-it16-world-join.py').read_text('utf-8')
        sessions = source.split('for attempt in (1, 2):', 1)[1]
        joined = sessions.index('wait_until(f"actual client joined')
        atlas = sessions.index('wait_until("joined client block atlas ready"')
        window = sessions.index('wait_until("joined client window on IT16 display"')
        probe = sessions.index('verify_world(rcon, origin, create=attempt == 1)')
        self.assertLess(joined, atlas)
        self.assertLess(atlas, window)
        self.assertLess(window, probe)
        self.assertIn('lambda: find_client_window(env) is not None', sessions[window:probe])


class DirectoryTests(unittest.TestCase):
    def test_disposable_directory_and_legacy_safe_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            normal = root / 'run/legacy/1.20.1-forge'
            normal.mkdir(parents=True)
            (normal / 'keep').write_text('developer world', encoding='utf-8')
            base = root / 'run/it16/legacy/1.20.1-forge'
            base.mkdir(parents=True)
            (base / 'old.log').write_text('stale join', encoding='utf-8')
            server, client = it16.prepare_directories(base, '1.20.1-forge', 25588, 25589, 'test-secret')
            self.assertTrue((normal / 'keep').is_file())
            self.assertFalse((base / 'old.log').exists())
            props = it16.read_properties(server / 'server.properties')
            for k, v in {'server-ip': '127.0.0.1', 'online-mode': 'false', 'white-list': 'false',
                         'server-port': '25588', 'rcon.port': '25589', 'enable-rcon': 'true',
                         'rcon.password': 'test-secret', 'level-name': it16.WORLD}.items():
                self.assertEqual(props[k], v)
            self.assertIn('guiScale:2', (client / 'options.txt').read_text())
            self.assertFalse((client / 'servers.dat').exists())

    def test_26_2_fallback_only_writes_a_real_local_server_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, client = it16.prepare_directories(Path(tmp) / 'it16', '26.2-neoforge', 35588, 35589, 'secret')
            data = (client / 'servers.dat').read_bytes()
            self.assertTrue(data.startswith(b'\x0a\x00\x00\x09'))
            self.assertIn(b'127.0.0.1:35588', data)
            self.assertIn(b'Iron Tanks IT16', data)
            self.assertIn('showLoadWarnings = false', (client / 'config/neoforge-client.toml').read_text())

    def test_legacy_client_cache_is_seeded_without_sharing_mutable_jars(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            home = root / 'gradle'
            generated = home / 'caches/forge_gradle/minecraft_user_repo/mapped.jar'
            generated.parent.mkdir(parents=True)
            generated.write_bytes(b'original mapped jar')
            lock = generated.parent / 'cache.lock'
            lock.write_bytes(b'lock')
            base = root / 'it16'
            base.mkdir()
            env = {'GRADLE_USER_HOME': str(home), 'DISPLAY': ':9'}
            normal = it16.client_environment('1.20.1-forge', env, base)
            self.assertEqual(normal, env)
            self.assertFalse((base / '.client-gradle-home').exists())
            client = it16.client_environment('1.19.2-forge', env, base)
            self.assertNotEqual(client['GRADLE_USER_HOME'], env['GRADLE_USER_HOME'])
            self.assertEqual(client['DISPLAY'], ':9')
            clone = Path(client['GRADLE_USER_HOME']) / generated.relative_to(home)
            self.assertEqual(clone.read_bytes(), generated.read_bytes())
            self.assertFalse((clone.parent / 'cache.lock').exists())
            clone.write_bytes(b'client regenerated jar')
            self.assertEqual(generated.read_bytes(), b'original mapped jar')

    def test_archiving_removes_stale_join_markers(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            server = base / 'server'
            (server / 'logs').mkdir(parents=True)
            latest = server / 'logs/latest.log'
            latest.write_text('IT16_Tester joined the game\n', encoding='utf-8')
            it16.archive_latest(server, 'server-1', base)
            self.assertFalse(latest.exists())
            self.assertTrue(it16.JOIN.search((base / 'server-1-latest.log').read_text()))
            self.assertFalse(it16.JOIN.search(it16.read_log(latest)))


class ProtocolTests(unittest.TestCase):
    def test_packet_roundtrip_and_fragmented_reads(self):
        left, right = socket.socketpair()
        with left, right:
            wire = it16.packet(17, 0, 'Test passed, count: 1')
            left.sendall(wire[:5])
            left.sendall(wire[5:])
            self.assertEqual(it16.receive(right), (17, 0, 'Test passed, count: 1'))

    def test_invalid_packet_fails(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(struct.pack('<i', 9))
            with self.assertRaises(RuntimeError):
                it16.receive(right)

    def test_truncated_packet_fails(self):
        left, right = socket.socketpair()
        with left, right:
            left.sendall(it16.packet(17, 0, 'Test passed')[:-3])
            left.shutdown(socket.SHUT_WR)
            with self.assertRaises(ConnectionError):
                it16.receive(right)

    def test_execute_never_accepts_arbitrary_or_inconsistent_reply(self):
        self.assertTrue(it16.execute_passed('Test passed, count: 1'))
        self.assertTrue(it16.execute_passed('Test passed. Count: 1\n'))
        self.assertTrue(it16.execute_passed('Test passed.'))
        self.assertFalse(it16.execute_passed('Test failed.'))
        self.assertFalse(it16.execute_passed('Test failed'))
        for invalid in ('', 'Test passed, count: 0', 'Test failed, count: 1', 'Test passed. Count: 0', 'Test failed. Count: 1', 'server says passed'):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                it16.execute_passed(invalid)

    def test_player_name_cannot_be_substring_or_unstructured_text(self):
        self.assertEqual(it16.online_players('There are 0 of a max of 1 players online: '), set())
        self.assertEqual(it16.online_players('There are 1 of a max of 1 players online: IT16_Tester'), {it16.PLAYER})
        self.assertNotIn(it16.PLAYER, it16.online_players('There are 1 of a max of 1 players online: IT16_Tester2'))
        for invalid in ('IT16_Tester', 'players online: IT16_Tester, IT16_Tester', 'players online: Test player'):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                it16.online_players(invalid)

    def test_position_floors_negative_values_and_rejects_bad_data(self):
        self.assertEqual(it16.parse_position('IT16_Tester has the following entity data: [-1.2d, -60.0d, 2.5d]'), (-2, -60, 2))
        for invalid in ('', '[1d, 2d]', '[NaN, 0d, 0d]', '[1d, 2d, hello]'):
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                it16.parse_position(invalid)


class ClientWindowTests(unittest.TestCase):
    @staticmethod
    def reply(stdout, returncode=0, stderr=''):
        return Mock(stdout=stdout, returncode=returncode, stderr=stderr)

    @staticmethod
    def details(width, height, state='IsViewable', kind='InputOutput'):
        return f'  Width: {width}\n  Height: {height}\n  Class: {kind}\n  Map State: {state}\n'

    def test_title_independent_window_selection(self):
        tree = self.reply('  Root window id: 0x50d\n     3 children:\n'
                          '     0x200001 (has no name): () 1x1+0+0\n'
                          '     0x200002 "BuildCraft": () 854x480+0+0\n'
                          '     0x200003 "Minecraft helper": () 1280x720+0+0\n')
        with patch.object(it16.subprocess, 'run', side_effect=[tree,
                self.reply(self.details(1, 1)), self.reply(self.details(854, 480)),
                self.reply(self.details(1280, 720, 'IsUnMapped'))]) as run:
            self.assertEqual(it16.find_client_window({'DISPLAY': ':9'}), '0x200002')
            self.assertEqual(run.call_args_list[0].args[0], ['xwininfo', '-root', '-children'])

    def test_unnamed_visible_window_can_be_focused(self):
        with patch.object(it16.subprocess, 'run', side_effect=[
                self.reply('     0x1234 (has no name): () 854x480+0+0\n'),
                self.reply(self.details(854, 480)), self.reply('')]) as run:
            self.assertTrue(it16.focus_client({'DISPLAY': ':7'}))
            self.assertEqual(run.call_args.args[0], ['xdotool', 'windowfocus', '--sync', '0x1234'])

    def test_no_window_and_ambiguous_window_fail_closed(self):
        with patch.object(it16.subprocess, 'run', return_value=self.reply('0 children.\n')):
            self.assertIsNone(it16.find_client_window({}))
        with patch.object(it16.subprocess, 'run', side_effect=[
                self.reply('     0x10 "A"\n     0x11 "B"\n'),
                self.reply(self.details(854, 480)), self.reply(self.details(854, 480))]):
            with self.assertRaisesRegex(RuntimeError, 'Expected one visible game window'):
                it16.find_client_window({})



class FakeWorld:
    """Only a unit-test double for command parsing; never used in CI runtime."""
    def __init__(self):
        self.blocks = {}
        self.calls = []
        self.player = it16.PLAYER
        self.bad_entity = None

    def __call__(self, command):
        self.calls.append(command)
        tokens = command.split()
        if command == 'list':
            return f'There are 1 of a max of 1 players online: {self.player}'
        if tokens[0] == 'tp':
            return f'Teleported {tokens[1]} to {tokens[2]} {tokens[3]} {tokens[4]}'
        if tokens[0] == 'setblock':
            position, block = ' '.join(tokens[1:4]), tokens[4]
            self.blocks[position] = block
            return 'Changed the block at ' + position
        if tokens[:3] == ['execute', 'if', 'block']:
            return 'Test passed' if self.blocks.get(' '.join(tokens[3:6])) == tokens[6] else 'Test failed'
        if tokens[:3] == ['data', 'get', 'block']:
            position = ' '.join(tokens[3:6])
            block = self.blocks.get(position, 'minecraft:air')
            if self.bad_entity == position:
                return 'Block has the following block data: "minecraft:chest"'
            if block in ('irontanks:creative_tank', 'irontanks:void_tank', 'buildcraftfactory:tank'):
                entity = block
            elif block.startswith('irontanks:'):
                entity = 'irontanks:tank'
            else:
                return 'The target block is not a block entity'
            return f'Block has the following block data: "{entity}"'
        raise AssertionError(f'Unexpected command {command}')


class WorldProbeTests(unittest.TestCase):
    def test_all_tanks_and_stack_checked_without_recreating_on_rejoin(self):
        origin = (0, -60, 0)
        world = FakeWorld()
        it16.verify_world(world, origin, create=True)
        fixture = it16.fixtures(origin)
        self.assertEqual(len(fixture), 15)
        self.assertEqual(len({pos for pos, _, _ in fixture}), len(fixture))
        self.assertEqual(len({block for _, block, _ in fixture if block.startswith('irontanks:')}), 13)
        self.assertIn(('-1 -59 4', 'irontanks:iron_tank', 'irontanks:tank'), fixture)
        before = dict(world.blocks)
        world.calls.clear()
        it16.verify_world(world, origin, create=False)
        self.assertEqual(world.blocks, before)
        self.assertFalse(any(call.startswith(('setblock ', 'tp ')) for call in world.calls))

    def test_missing_block_after_restart_is_failure_not_recreated(self):
        world = FakeWorld()
        origin = (0, -60, 0)
        it16.verify_world(world, origin, create=True)
        world.blocks.pop(it16.fixtures(origin)[0][0])
        with self.assertRaisesRegex(RuntimeError, 'missing'):
            it16.verify_world(world, origin, create=False)

    def test_wrong_block_entity_fails_even_when_block_present(self):
        world = FakeWorld()
        origin = (0, -60, 0)
        it16.verify_world(world, origin, create=True)
        world.bad_entity = it16.fixtures(origin)[0][0]
        with self.assertRaisesRegex(RuntimeError, 'Wrong block entity'):
            it16.verify_world(world, origin, create=False)

    def test_no_online_client_is_a_failure(self):
        world = FakeWorld()
        world.player = 'OtherPlayer'
        with self.assertRaisesRegex(RuntimeError, 'not online'):
            it16.verify_world(world, (0, -60, 0), create=True)

    def test_save_requires_confirmation_and_nonempty_level_dat(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            world = root / it16.WORLD
            world.mkdir()
            with self.assertRaisesRegex(RuntimeError, 'missing or empty'):
                it16.save_world(lambda _: 'Saved the game', root)
            level = world / 'level.dat'
            level.write_bytes(b'')
            with self.assertRaisesRegex(RuntimeError, 'missing or empty'):
                it16.save_world(lambda _: 'Saved the game', root)
            level.write_bytes(b'example world data')
            with self.assertRaisesRegex(RuntimeError, 'not confirmed'):
                it16.save_world(lambda _: 'Saving the game', root)
            self.assertEqual(it16.save_world(lambda _: 'Saving the game... Saved the game', root), level)


class OilProbeTests(unittest.TestCase):
    @staticmethod
    def reply(snbt):
        return f'Block has the following block data: {snbt}'

    def test_exact_native_fluid_nbt_both_loader_formats(self):
        for snbt in ('{Amount: 1000, FluidName: "buildcraftenergy:oil"}',
                     '{id: "buildcraftenergy:oil", amount: 1000}',
                     '{amount: 1000, id: "buildcraftenergy:oil", components: {}}',
                     '{FluidName: "buildcraftenergy:oil", Amount: 1000, Tag: {}}'):
            with self.subTest(snbt=snbt):
                self.assertEqual(it16.parse_tank_data(self.reply(snbt)), (it16.OIL, 1000))
        for snbt in ('{}', '{FluidName: "minecraft:empty", Amount: 0}',
                     '{id: "minecraft:empty", amount: 0}', '{Empty: "Empty"}'):
            with self.subTest(snbt=snbt):
                self.assertEqual(it16.parse_tank_data(self.reply(snbt)), it16.EMPTY_TANK)

    def test_malformed_or_ambiguous_nbt_cannot_pass_as_empty_or_oil(self):
        for reply in ('', 'Found no elements matching tanks.tank',
                      self.reply('{id: "irontanks:tank", tanks: {tank: {}}}'),
                      self.reply('{id: "buildcraftenergy:oil"}'),
                      self.reply('{id: "buildcraftenergy:oil", amount: 0}'),
                      self.reply('{id: "minecraft:empty", amount: 1000}'),
                      self.reply('{id: "buildcraftenergy:oil", amount: -1}'),
                      self.reply('{id: "buildcraftenergy:oil", amount: 1000, amount: 2000}'),
                      self.reply('{id: "buildcraftenergy:oil", Amount: 1000}'),
                      self.reply('{id: "buildcraftenergy:oil", amount: 1000, components: {custom: 1}}')):
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                it16.parse_tank_data(reply)

    def test_bucket_counts_are_read_only_and_validate_actual_player(self):
        rcon = Mock(return_value='Found 1 matching item(s) on player IT16_Tester')
        self.assertEqual(it16.matching_items(rcon, it16.OIL_BUCKET), 1)
        rcon.assert_called_once_with(f'clear {it16.PLAYER} {it16.OIL_BUCKET} 0')
        rcon.return_value = 'No items were found on player IT16_Tester'
        self.assertEqual(it16.matching_items(rcon, it16.OIL_BUCKET), 0)
        for reply in ('', 'Cleared 1 item(s) from player IT16_Tester',
                      'Found 1 matching item(s) on player IT16_Tester2'):
            rcon.return_value = reply
            with self.subTest(reply=reply), self.assertRaises(RuntimeError):
                it16.matching_items(rcon, it16.OIL_BUCKET)

    def test_expected_snapshot_covers_all_fixtures_and_liquid_balancing(self):
        origin = (0, -60, 0)
        expected = it16.expected_oil(origin)
        self.assertEqual(len(expected), 15)
        self.assertEqual(sum(mb for _, mb in expected.values()), 14000)
        for position, block, _ in it16.fixtures(origin):
            if block == 'irontanks:void_tank' or position == '-1 -59 4':
                self.assertEqual(expected[position], it16.EMPTY_TANK)
            elif position == '-1 -60 4':
                self.assertEqual(expected[position], (it16.OIL, 2000))
            else:
                self.assertEqual(expected[position], (it16.OIL, 1000))

    def test_oil_snapshot_rejects_lost_duplicated_or_changed_fluid(self):
        origin = (0, -60, 0)
        expected = it16.expected_oil(origin)
        state = expected.copy()
        calls = []
        def rcon(command):
            calls.append(command)
            if command == 'list':
                return 'There are 1 of a max of 1 players online: IT16_Tester'
            position = ' '.join(command.split()[3:6])
            self.assertTrue(command.startswith('data get block '))
            self.assertTrue(command.endswith(' tanks.tank'))
            fluid, mb = state[position]
            return self.reply(f'{{id: "{fluid}", amount: {mb}}}' if mb else '{}')
        before = it16.verify_oil(rcon, expected)
        self.assertEqual(it16.verify_oil(rcon, expected), before)
        self.assertEqual(before['-1 -60 4'], {'fluid': it16.OIL, 'amount_mb': 2000})
        for value in (it16.EMPTY_TANK, (it16.OIL, 1000), (it16.OIL, 3000), ('minecraft:water', 2000)):
            state['-1 -60 4'] = value
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, 'Oil persistence mismatch'):
                it16.verify_oil(rcon, expected)
        self.assertTrue(all(c == 'list' or c.startswith('data get block ') for c in calls))

    def test_aim_uses_clear_aisles_and_reaches_tank_hitbox(self):
        origin = (10, -60, 20)
        blocks = {position for position, _, _ in it16.fixtures(origin)}
        for position in blocks:
            with self.subTest(position=position):
                x, y, z = map(int, position.split())
                commands = []
                def rcon(command):
                    commands.append(command)
                    if command.startswith('execute if block '):
                        return 'Test passed'
                    if command.startswith('tp '):
                        return 'Teleported IT16_Tester'
                    return 'Changed the block'
                front = it16.aim_at_tank(rcon, position, origin[1])
                self.assertNotIn(front, blocks)
                self.assertNotIn(f'{x} {origin[1]} {z - 2}', blocks)
                self.assertNotIn(f'{x} {origin[1] + 1} {z - 2}', blocks)
                pitch = float(commands[-1].split()[-1])
                # A center ray enters BCCE's 2..14/16 tank shape from the front.
                import math
                hit_y = origin[1] + 1.62 - math.tan(math.radians(pitch)) * 1.625
                self.assertLess(y, hit_y)
                self.assertLess(hit_y, y + 1)

    def test_real_click_contract_checks_inventory_and_void_transient(self):
        origin = (0, -60, 0)
        world = OilWorld(origin)
        evidence = []
        with patch.object(it16, 'focus_client', return_value=True), \
             patch.object(it16, 'client_input', side_effect=world.input), \
             patch.object(it16.time, 'sleep'):
            it16.fill_tanks_with_oil(world, origin, {}, [], lambda: None, evidence)
        self.assertEqual(len(evidence), 15)
        self.assertEqual(world.clicks, 15)
        self.assertEqual(world.state, it16.expected_oil(origin))
        void = next(e for e in evidence if e['block'] == 'irontanks:void_tank')
        self.assertGreater(void['observed_void_mb'], 0)
        self.assertEqual(void['discarded_mb'], 1000)
        self.assertFalse(any(c.startswith('data merge ') or c.startswith('data modify ') for c in world.calls))

    def test_void_tank_must_receive_oil_not_just_be_empty(self):
        origin = (0, -60, 0)
        world = OilWorld(origin)
        world.skip_void = True
        # Short-circuit only the polling delays for the unit test, not the condition.
        def once(label, predicate, processes, timeout, check, **kwargs):
            if not predicate():
                raise TimeoutError(label)
        with patch.object(it16, 'focus_client', return_value=True), \
             patch.object(it16, 'client_input', side_effect=world.input), \
             patch.object(it16, 'wait_until', side_effect=once), \
             patch.object(it16.time, 'sleep'):
            with self.assertRaisesRegex(TimeoutError, 'actual oil entered void tank'):
                it16.fill_tanks_with_oil(world, origin, {}, [], lambda: None, [])

    def test_normal_conserves_oil_and_creative_is_renewable(self):
        origin = (0, -60, 0)
        world = OilWorld(origin)
        world.state.update(it16.expected_oil(origin))
        evidence = []
        with patch.object(it16, 'focus_client', return_value=True), \
             patch.object(it16, 'client_input', side_effect=world.input), \
             patch.object(it16.time, 'sleep'):
            it16.verify_bucket_extraction(world, origin, {}, [], lambda: None, evidence)
        self.assertEqual(world.state, it16.expected_oil(origin))
        self.assertEqual(world.clicks, 6)
        self.assertEqual([(e['block'], e['remaining_mb']) for e in evidence], [
            ('irontanks:copper_tank', 0), ('irontanks:creative_tank', 1000),
            ('irontanks:creative_tank', 1000), ('buildcraftfactory:tank', 0),
        ])
        self.assertFalse(any(c.startswith('data merge ') or c.startswith('data modify ') for c in world.calls))

    def test_creative_that_loses_fluid_and_normal_that_duplicates_are_rejected(self):
        origin = (0, -60, 0)
        for block, remain in [('irontanks:creative_tank', False), ('irontanks:copper_tank', True)]:
            world = OilWorld(origin)
            world.state.update(it16.expected_oil(origin))
            world.extraction_overrides[block] = remain
            with self.subTest(block=block), \
                 patch.object(it16, 'focus_client', return_value=True), \
                 patch.object(it16, 'client_input', side_effect=world.input), \
                 patch.object(it16.time, 'sleep'), \
                 self.assertRaisesRegex(RuntimeError, f'{block} extraction 1: expected'):
                it16.verify_bucket_extraction(world, origin, {}, [], lambda: None, [])

    def test_rejoin_only_reads_oil_and_does_not_fill_again(self):
        source = (ROOT / 'scripts/ci-it16-world-join.py').read_text('utf-8')
        self.assertIn('if attempt == 1:\n                fill_tanks_with_oil(', source)
        self.assertIn('reloaded != result["oil_before_restart"]', source)
        self.assertIn('result["oil_after_restart"] = snapshot', source)
        self.assertIn('result["oil_before_restart"] = snapshot', source)


class OilWorld:
    """Unit-test double for input and RCON only, never used by the runtime harness."""
    def __init__(self, origin):
        self.origin = origin
        self.blocks = {position: block for position, block, _ in it16.fixtures(origin)}
        self.state = {position: it16.EMPTY_TANK for position in self.blocks}
        self.calls = []
        self.target = None
        self.inventory = None
        self.clicks = 0
        self.transient = None
        self.skip_void = False
        self.extraction_overrides = {}

    def __call__(self, command):
        self.calls.append(command)
        tokens = command.split()
        if command == 'list':
            return 'There are 1 of a max of 1 players online: IT16_Tester'
        if tokens[:3] == ['data', 'get', 'block']:
            position = ' '.join(tokens[3:6])
            assert tokens[6] == 'tanks.tank'
            if self.transient == position:
                self.transient = None
                self.state[position] = it16.EMPTY_TANK
                return 'Block has the following block data: {id: "buildcraftenergy:oil", amount: 920}'
            fluid, mb = self.state[position]
            return (f'Block has the following block data: {{id: "{fluid}", amount: {mb}}}' if mb
                    else 'Block has the following block data: {}')
        if tokens[0] == 'setblock':
            assert tokens[4] == 'minecraft:stone'
            return 'Changed the block'
        if tokens[:2] == ['execute', 'if']:
            return 'Test passed'
        if tokens[0] == 'gamemode':
            return 'Game mode changed'
        if tokens[0] == 'tp':
            import math
            x, ground, stand_z, yaw, pitch = map(float, tokens[2:])
            y = math.floor(ground + 1.62 - math.tan(math.radians(pitch)) * 2.0)
            self.target = f'{math.floor(x)} {y} {math.floor(stand_z + 2.0)}'
            assert self.target in self.blocks
            return 'Teleported IT16_Tester'
        if tokens[0] == 'clear':
            if len(tokens) == 2:
                self.inventory = None
                return 'Cleared inventory'
            assert tokens[3] == '0'
            return ('Found 1 matching item(s) on player IT16_Tester' if self.inventory == tokens[2]
                    else 'No items were found on player IT16_Tester')
        if tokens[:3] == ['item', 'replace', 'entity']:
            assert tokens[4:6] == ['hotbar.0', 'with'] and tokens[7:] == ['1']
            assert tokens[6] in (it16.OIL_BUCKET, it16.EMPTY_BUCKET)
            self.inventory = tokens[6]
            return 'Replaced slot'
        raise AssertionError(f'Unexpected command {command}')

    def input(self, env, *args):
        if args == ('key', '--clearmodifiers', '1'):
            return ''
        assert args == ('click', '3')
        self.clicks += 1
        if self.inventory == it16.EMPTY_BUCKET:
            block = self.blocks[self.target]
            assert self.state[self.target] == (it16.OIL, 1000)
            self.inventory = it16.OIL_BUCKET
            if not self.extraction_overrides.get(block, block == 'irontanks:creative_tank'):
                self.state[self.target] = it16.EMPTY_TANK
            return ''
        assert self.inventory == it16.OIL_BUCKET
        self.inventory = it16.EMPTY_BUCKET
        if self.blocks[self.target] == 'irontanks:void_tank':
            if not self.skip_void:
                self.transient = self.target
            return ''
        x, y, z = map(int, self.target.split())
        destination = self.target if y == self.origin[1] else f'{x} {y - 1} {z}'
        self.state[destination] = (it16.OIL, self.state[destination][1] + 1000)
        return ''


class RuntimeGuardTests(unittest.TestCase):
    def test_fatal_error_and_resource_error_are_not_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'latest.log'
            for line in ('NoClassDefFoundError: example', 'Missing model for variant irontanks:iron_tank',
                         'Failed to create backend OpenGL\nFailed to create backend Vulkan'):
                with self.subTest(line=line):
                    p.write_text(line, encoding='utf-8')
                    with self.assertRaises(RuntimeError):
                        it16.check_logs([], client_paths=[p])

    def test_exit_zero_before_join_is_still_a_failure(self):
        proc = Mock(pid=42, returncode=0)
        proc.poll.return_value = 0
        with self.assertRaisesRegex(RuntimeError, 'prematurely'):
            it16.wait_until('join', lambda: True, [proc], 1, lambda: None)

    def test_timeout_does_not_turn_into_success(self):
        proc = Mock()
        proc.poll.return_value = None
        with patch.object(it16.time, 'monotonic', side_effect=[0, 0, 2]), patch.object(it16.time, 'sleep'):
            with self.assertRaises(TimeoutError):
                it16.wait_until('join', lambda: False, [proc], 1, lambda: None)

    def test_join_requires_named_real_player(self):
        self.assertFalse(it16.JOIN.search('Dev joined the game'))
        self.assertFalse(it16.JOIN.search('IT16_Tester2 joined the game'))
        self.assertTrue(it16.JOIN.search('[Server thread/INFO]: IT16_Tester joined the game'))
        self.assertFalse(it16.JOIN.search('Created: minecraft:textures/atlas/blocks.png-atlas'))


if __name__ == '__main__':
    unittest.main()
