#!/usr/bin/env python3
"""IT16: launch a real Iron Tanks server and client, save, restart and rejoin.

Uses the existing loader-specific Gradle run tasks (with the pinned BuildCraft
runtime), a disposable loopback-only world, and RCON for authoritative live
world probes. Linux/Xvfb is required; normal developer run directories are untouched.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import signal
import socket
import struct
import subprocess
import sys
import time

from source_layout import ROOT, load_properties, read_properties, target_ids, target_layout

PLAYER = "IT16_Tester"
WORLD = "irontanks-it16-world"
OIL = "buildcraftenergy:oil"
OIL_BUCKET = "buildcraftenergy:oil/cool_bucket"
EMPTY_BUCKET = "minecraft:bucket"
BUCKET_MB = 1000
EMPTY_TANK = (None, 0)
READY = re.compile(r"Done \([0-9.,]+s\)!", re.I)
JOIN = re.compile(rf"\b{PLAYER} joined the game\b", re.I)
FATAL = re.compile(
    r"Crash report saved|Mod loading has failed|Loading errors encountered|"
    r"ExceptionInInitializerError|NoClassDefFoundError|UnsupportedClassVersionError|"
    r"ReportedException: Rendering|FATAL.*(?:Exception|Error)|"
    r"A fatal error has been detected|Failed to open OpenAL device", re.I)
RESOURCE = re.compile(
    r"(?:Missing model for variant|Failed to load model|Unable to load model|Using missing texture, unable to load)"
    r".*(?:irontanks|buildcraft)|(?:irontanks|buildcraft).*"
    r"(?:Missing model for variant|Failed to load model|Unable to load model|Using missing texture, unable to load)|"
    r"Invalid path in pack: (?:irontanks|buildcraft)", re.I)
BLOCK_ATLAS = re.compile(r"minecraft:textures/atlas/blocks\.png-atlas", re.I)
GUI_ATLAS = re.compile(r"minecraft:textures/atlas/gui\.png-atlas", re.I)
NORMAL_TANKS = (
    "copper_tank", "iron_tank", "silver_tank", "gold_tank", "diamond_tank",
    "obsidian_tank", "emerald_tank", "aluminium_tank", "stainlesssteel_tank",
    "titanium_tank", "tungstensteel_tank",
)


def matrix() -> dict:
    props = load_properties()
    rows = []
    for target in target_ids(props):
        generation = target_layout(target, props).generation
        game_java = props[f"target.{target}.java.version"]
        criteria = ROOT / "builds" / generation / "gradle/gradle-daemon-jvm.properties"
        gradle_java = read_properties(criteria)["toolchainVersion"] if criteria.is_file() else game_java
        versions = list(dict.fromkeys((game_java, gradle_java)))
        rows.append({"target": target, "generation": generation, "java": "\n".join(versions)})
    return {"include": rows}


def read_log(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return ""


def check_logs(paths: list[Path], *, client_paths: list[Path] = ()) -> None:
    for path in [*paths, *client_paths]:
        text = read_log(path)
        match = FATAL.search(text)
        if match:
            raise RuntimeError(f"Fatal runtime error in {path}: {match.group(0)}")
    for path in client_paths:
        text = read_log(path)
        match = RESOURCE.search(text)
        if match:
            raise RuntimeError(f"Mod resource error in {path}: {match.group(0)}")
        if "Failed to create backend OpenGL" in text and "Failed to create backend Vulkan" in text:
            raise RuntimeError("Both client rendering backends failed")


def packet(request_id: int, kind: int, payload: str) -> bytes:
    body = struct.pack("<ii", request_id, kind) + payload.encode("utf-8") + b"\0\0"
    return struct.pack("<i", len(body)) + body


def recv_exact(conn: socket.socket, length: int) -> bytes:
    result = bytearray()
    while len(result) < length:
        data = conn.recv(length - len(result))
        if not data:
            raise ConnectionError("RCON closed mid-packet")
        result.extend(data)
    return bytes(result)


def receive(conn: socket.socket) -> tuple[int, int, str]:
    size = struct.unpack("<i", recv_exact(conn, 4))[0]
    if not 10 <= size <= 4096:
        raise RuntimeError(f"Invalid RCON packet length: {size}")
    body = recv_exact(conn, size)
    if body[-2:] != b"\0\0":
        raise RuntimeError("Invalid RCON packet terminator")
    request_id, kind = struct.unpack("<ii", body[:8])
    return request_id, kind, body[8:-2].decode("utf-8", errors="replace")


class Rcon:
    def __init__(self, port: int, password: str, transcript: Path):
        self.port = port
        self.password = password
        self.transcript = transcript

    def __call__(self, command: str) -> str:
        with socket.create_connection(("127.0.0.1", self.port), timeout=12) as conn:
            conn.settimeout(12)
            conn.sendall(packet(16, 3, self.password))
            for _ in range(3):
                ident, kind, _ = receive(conn)
                if ident == -1:
                    raise RuntimeError("RCON authentication rejected")
                if ident == 16 and kind == 2:
                    break
            else:
                raise RuntimeError("No RCON authentication acknowledgement")
            conn.sendall(packet(17, 2, command))
            for _ in range(3):
                ident, kind, reply = receive(conn)
                if ident == 17 and kind == 0:
                    with self.transcript.open("a", encoding="utf-8") as out:
                        out.write(f"> {command}\n{reply}\n")
                    return reply
            raise RuntimeError(f"No RCON response to {command!r}")


def online_players(reply: str) -> set[str]:
    match = re.search(r"players online:\s*(.*)$", reply.strip(), re.I)
    if not match:
        raise RuntimeError(f"Unexpected /list reply: {reply!r}")
    players = [name.strip() for name in match[1].split(",") if name.strip()]
    if any(not re.fullmatch(r"[A-Za-z0-9_]{1,16}", name) for name in players):
        raise RuntimeError(f"Invalid /list reply: {reply!r}")
    if len(players) != len(set(players)):
        raise RuntimeError(f"Duplicate player in /list reply: {reply!r}")
    return set(players)


def execute_passed(reply: str) -> bool:
    match = re.fullmatch(r"Test (passed|failed)(?:(?:,|\.) count: (\d+))?\.?", reply.strip(), re.I)
    if not match:
        raise RuntimeError(f"Unexpected /execute reply: {reply!r}")
    passed = match[1].lower() == "passed"
    if match[2] is not None and passed != (int(match[2]) > 0):
        raise RuntimeError(f"Inconsistent /execute reply: {reply!r}")
    return passed


def parse_position(reply: str) -> tuple[int, int, int]:
    match = re.search(r"\[([^\[\]]+)\]\s*$", reply.strip())
    if not match:
        raise RuntimeError(f"No player position in {reply!r}")
    try:
        values = [float(part.strip().rstrip("dDfF")) for part in match[1].split(",")]
        if len(values) != 3 or not all(math.isfinite(v) for v in values):
            raise ValueError("not a finite XYZ position")
        return tuple(math.floor(v) for v in values)
    except ValueError as exc:
        raise RuntimeError(f"Invalid player position: {reply!r}") from exc


def fixtures(origin: tuple[int, int, int]) -> list[tuple[str, str, str | None]]:
    """All 13 tank blocks, a stacked normal tank, and the original BC tank."""
    x, y, z = origin
    names = [(f"irontanks:{name}", "irontanks:tank") for name in NORMAL_TANKS]
    names.extend((f"irontanks:{name}", f"irontanks:{name}") for name in ("creative_tank", "void_tank"))
    names.append(("buildcraftfactory:tank", None))
    result = [(f"{x + i % 5 - 2} {y} {z + 4 + 4 * (i // 5)}", block, entity)
              for i, (block, entity) in enumerate(names)]
    # Leave an unobstructed aisle for the player to use buckets on each row.
    # Upper tank directly touches the iron tank; exercise stacked tank rendering.
    result.append((f"{x - 1} {y + 1} {z + 4}", "irontanks:iron_tank", "irontanks:tank"))
    return result


def verify_world(rcon, origin: tuple[int, int, int], *, create: bool) -> None:
    if PLAYER not in online_players(rcon("list")):
        raise RuntimeError("The real client is not online")
    x, y, z = origin
    if create:
        # Look toward the probe blocks so the real client loads/renders their chunk.
        reply = rcon(f"tp {PLAYER} {x + 0.5} {y} {z + 0.5} 0 0")
        if f"teleported {PLAYER}".lower() not in reply.lower():
            raise RuntimeError(f"Could not face the joined client toward the fixtures: {reply!r}")
    for position, block, entity in fixtures(origin):
        if create:
            px, py, pz = map(int, position.split())
            if py == y:
                rcon(f"setblock {px} {py - 1} {pz} minecraft:stone")
                if not execute_passed(rcon(f"execute if block {px} {py - 1} {pz} minecraft:stone")):
                    raise RuntimeError(f"Could not prepare fixture support at {position}")
            changed = rcon(f"setblock {position} {block}")
            if "changed the block" not in changed.lower():
                raise RuntimeError(f"Could not place {block} at {position}: {changed!r}")
        if not execute_passed(rcon(f"execute if block {position} {block}")):
            raise RuntimeError(f"{block} missing at {position}")
        data = rcon(f"data get block {position} id")
        if "following block data" not in data.lower():
            raise RuntimeError(f"Block entity missing for {block} at {position}: {data!r}")
        if entity is not None and not re.search(rf":\s*[\"']?{re.escape(entity)}[\"']?\s*$", data):
            raise RuntimeError(f"Wrong block entity for {block} at {position}: {data!r}")


def parse_tank_data(reply: str) -> tuple[str | None, int]:
    """Read the actual BCCE tanks.tank compound, not the block entity's own id.

    Forge and legacy Fabric use FluidName/Amount; modern NeoForge and Fabric
    use id/amount. BCCE stores amounts in mB even on Fabric. The normal cool
    oil bucket has no custom fluid data. Reject unknown or contradictory
    fields rather than treating an unreadable tank as empty.
    """
    match = re.fullmatch(r"[^\r\n]*has the following block data:\s*\{(.*)\}\s*", reply.strip(), re.I)
    if not match:
        raise RuntimeError(f"Missing or unreadable tanks.tank compound: {reply!r}")
    body = match[1].strip()
    if not body:
        return EMPTY_TANK
    fields = {}
    for entry in body.split(","):
        field = re.fullmatch(r"\s*([A-Za-z_][A-Za-z_0-9]*|\"[A-Za-z_][A-Za-z_0-9]*\")\s*:\s*(.*?)\s*", entry)
        if not field:
            raise RuntimeError(f"Unrecognized tank NBT field: {reply!r}")
        key, value = field[1].strip('"'), field[2]
        if key in fields:
            raise RuntimeError(f"Duplicate tank NBT field: {reply!r}")
        fields[key] = value
    # An untagged bucket can serialize an empty component/tag patch.
    for key in ("Tag", "components"):
        if key in fields and not re.fullmatch(r"\{\s*\}", fields.pop(key)):
            raise RuntimeError(f"Unexpected custom oil data: {reply!r}")
    if not fields or fields == {"Empty": '"Empty"'} or fields == {"Empty": "'Empty'"}:
        return EMPTY_TANK
    if set(fields) == {"FluidName", "Amount"}:
        raw_id, raw_amount = fields["FluidName"], fields["Amount"]
    elif set(fields) == {"id", "amount"}:
        raw_id, raw_amount = fields["id"], fields["amount"]
    else:
        raise RuntimeError(f"Unrecognized fluid stack NBT: {reply!r}")
    fluid = re.fullmatch(r"(['\"])([a-z0-9_.-]+:[a-z0-9_./-]+)\1", raw_id)
    amount = re.fullmatch(r"([0-9]+)[bBsSlL]?", raw_amount)
    if not fluid or not amount:
        raise RuntimeError(f"Invalid fluid id or amount: {reply!r}")
    fluid_id, mb = fluid[2], int(amount[1])
    if fluid_id == "minecraft:empty" and mb == 0:
        return EMPTY_TANK
    if fluid_id == "minecraft:empty" or mb == 0:
        raise RuntimeError(f"Inconsistent fluid id/amount: {reply!r}")
    return fluid_id, mb


def read_tank(rcon, position: str) -> tuple[str | None, int]:
    return parse_tank_data(rcon(f"data get block {position} tanks.tank"))


def matching_items(rcon, item: str) -> int:
    # /clear with maxCount=0 only counts items. It does not modify inventory,
    # and works before and after the ItemStack data-component migration.
    reply = rcon(f"clear {PLAYER} {item} 0").strip()
    if reply == f"No items were found on player {PLAYER}":
        return 0
    match = re.fullmatch(rf"Found ([0-9]+) matching item(?:\(s\)|s)? on player {PLAYER}", reply)
    if not match:
        raise RuntimeError(f"Unexpected read-only inventory count for {item}: {reply!r}")
    return int(match[1])


def expected_oil(origin: tuple[int, int, int]) -> dict[str, tuple[str | None, int]]:
    """One actual bucket per fixture; liquid in the connected upper tank settles below."""
    expected = {}
    for position, block, _ in fixtures(origin):
        x, y, z = map(int, position.split())
        if block == "irontanks:void_tank":
            expected[position] = EMPTY_TANK
        elif y > origin[1]:
            expected[position] = EMPTY_TANK
            below = f"{x} {y - 1} {z}"
            if expected.get(below) != (OIL, BUCKET_MB):
                raise RuntimeError("Invalid vertical oil fixture")
            expected[below] = (OIL, 2 * BUCKET_MB)
        else:
            expected[position] = (OIL, BUCKET_MB)
    return expected


def verify_oil(rcon, expected: dict[str, tuple[str | None, int]]) -> dict:
    if PLAYER not in online_players(rcon("list")):
        raise RuntimeError("Cannot verify tank oil without the joined client")
    evidence = {}
    for position, wanted in expected.items():
        actual = read_tank(rcon, position)
        if actual != wanted:
            raise RuntimeError(f"Oil persistence mismatch at {position}: expected {wanted!r}, found {actual!r}")
        evidence[position] = {"fluid": actual[0], "amount_mb": actual[1]}
    return evidence


def client_input(env: dict[str, str], *args: str) -> str:
    return subprocess.run(["xdotool", *args], env=env, check=True, capture_output=True,
                          text=True, timeout=15).stdout


def find_client_window(env: dict[str, str]) -> str | None:
    """Find the game window on our private X server, without assuming WM_NAME.

    GLFW/SDL and modded clients can change the title or publish only one of
    the two X11 title properties. Xvfb has no window manager; its immediate
    root children are the actual top-level windows. Ignore hidden helper
    windows and tiny cursor surfaces. Ambiguity is a failure, never a click
    on an arbitrary window.
    """
    def info(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["xwininfo", *args], env=env, capture_output=True,
                              text=True, timeout=10)

    tree = info("-root", "-children")
    if tree.returncode != 0:
        raise RuntimeError(f"Cannot inspect private X display: {tree.stderr.strip()}")
    candidates = []
    for window in re.findall(r"^\s+(0x[0-9a-fA-F]+)\s+", tree.stdout, re.M):
        details = info("-id", window)
        # A splash/helper window can disappear between enumeration and lookup.
        if details.returncode != 0:
            if "Bad Drawable" in details.stderr or "BadWindow" in details.stderr or "No such window" in details.stderr:
                continue
            raise RuntimeError(f"Cannot inspect X window {window}: {details.stderr.strip()}")
        data = details.stdout
        geometry = dict(re.findall(r"^\s*(Width|Height):\s*(\d+)\s*$", data, re.M))
        if ("Map State: IsViewable" in data and "Class: InputOutput" in data
                and int(geometry.get("Width", 0)) >= 320 and int(geometry.get("Height", 0)) >= 240):
            candidates.append(window)
    if len(candidates) > 1:
        raise RuntimeError(f"Expected one visible game window on private display, got {candidates}")
    return candidates[0] if candidates else None


def focus_client(env: dict[str, str]) -> bool:
    window = find_client_window(env)
    if window is None:
        return False
    client_input(env, "windowfocus", "--sync", window)
    return True


def aim_at_tank(rcon, position: str, ground_y: int) -> str:
    """Teleport to the aisle, with the vanilla first-person eye ray through the tank center."""
    x, y, z = map(int, position.split())
    support = f"{x} {ground_y - 1} {z - 2}"
    rcon(f"setblock {support} minecraft:stone")
    if not execute_passed(rcon(f"execute if block {support} minecraft:stone")):
        raise RuntimeError(f"Could not prepare bucket interaction support at {support}")
    # Check the click corridor before/after use; a missed click must not be
    # mistaken for filling the void tank by spilling oil into the world.
    front = f"{x} {y} {z - 1}"
    if not execute_passed(rcon(f"execute if block {front} minecraft:air")):
        raise RuntimeError(f"Obstructed bucket interaction at {front}")
    pitch = math.degrees(math.atan2(ground_y + 1.62 - (y + 0.5), 2.0))
    reply = rcon(f"tp {PLAYER} {x + 0.5} {ground_y} {z - 1.5} 0 {pitch:.6f}")
    if f"teleported {PLAYER}".lower() not in reply.lower():
        raise RuntimeError(f"Could not aim real client at {position}: {reply!r}")
    return front


def click_tank_with_bucket(rcon, position: str, ground_y: int, env: dict[str, str], item: str) -> str:
    """Supply one real bucket and click the tank with the actual client."""
    front = aim_at_tank(rcon, position, ground_y)
    other = EMPTY_BUCKET if item == OIL_BUCKET else OIL_BUCKET
    rcon(f"clear {PLAYER}")
    rcon(f"item replace entity {PLAYER} hotbar.0 with {item} 1")
    if matching_items(rcon, item) != 1 or matching_items(rcon, other) != 0:
        raise RuntimeError(f"Failed to prepare exactly one {item} at {position}")
    if not focus_client(env):
        raise RuntimeError("Minecraft window disappeared before bucket interaction")
    client_input(env, "key", "--clearmodifiers", "1")
    # Let both teleport and inventory packets reach the real client before use.
    time.sleep(1)
    client_input(env, "click", "3")
    return front


def fill_tanks_with_oil(rcon, origin: tuple[int, int, int], env: dict[str, str],
                        processes: list[subprocess.Popen], check, evidence: list[dict]) -> None:
    """Use real survival-player bucket clicks; never /data merge or synthetic fluid insertion."""
    fixture_list = fixtures(origin)
    expected = {position: EMPTY_TANK for position, _, _ in fixture_list}
    verify_oil(rcon, expected)
    wait_until("visible Minecraft window", lambda: focus_client(env), processes, 60, check)
    rcon(f"gamemode survival {PLAYER}")
    if not execute_passed(rcon(f"execute if entity @a[name={PLAYER},gamemode=survival]")):
        raise RuntimeError("The bucket probe requires survival mode")
    # Wait for the client to leave its terrain-download screen and handle input.
    time.sleep(3)
    for position, block, _ in fixture_list:
        ensure_running(processes)
        check()
        x, y, z = map(int, position.split())
        front = click_tank_with_bucket(rcon, position, origin[1], env, OIL_BUCKET)
        record = {"position": position, "block": block, "input_mb": BUCKET_MB}
        if block == "irontanks:void_tank":
            # The void tank destroys 80 mB/tick. Observe a real positive oil
            # state first, otherwise an empty void tank would be a false pass.
            def saw_void_oil():
                fluid, amount = read_tank(rcon, position)
                if fluid == OIL and 0 < amount <= BUCKET_MB:
                    record["observed_void_mb"] = amount
                    return True
                if (fluid, amount) != EMPTY_TANK:
                    raise RuntimeError(f"Unexpected void tank contents: {(fluid, amount)!r}")
                return False
            wait_until(f"actual oil entered void tank at {position}", saw_void_oil,
                       processes, 10, check, poll_interval=0.05)
        wait_until(f"oil bucket consumed at {position}", lambda: matching_items(rcon, OIL_BUCKET) == 0,
                   processes, 15, check, poll_interval=0.25)
        if matching_items(rcon, EMPTY_BUCKET) != 1:
            raise RuntimeError(f"Bucket interaction did not return exactly one empty bucket at {position}")
        if not execute_passed(rcon(f"execute if block {front} minecraft:air")):
            raise RuntimeError(f"Oil spilled into the world instead of {block} at {position}")
        if block == "irontanks:void_tank":
            wait_until(f"void tank discarded oil at {position}", lambda: read_tank(rcon, position) == EMPTY_TANK,
                       processes, 20, check, poll_interval=0.25)
            record["discarded_mb"] = BUCKET_MB
        else:
            destination = position if y == origin[1] else f"{x} {y - 1} {z}"
            expected[destination] = (OIL, expected[destination][1] + BUCKET_MB)
            wait_until(f"exact oil amount at {destination}",
                       lambda: read_tank(rcon, destination) == expected[destination],
                       processes, 15, check, poll_interval=0.25)
            if destination != position:
                wait_until(f"upper tank drained into lower tank at {position}",
                           lambda: read_tank(rcon, position) == EMPTY_TANK,
                           processes, 15, check, poll_interval=0.25)
            record.update(storage_position=destination, stored_total_mb=expected[destination][1])
        evidence.append(record)
        print(f"IT16: actual oil bucket used on {block} at {position}", flush=True)
    if expected != expected_oil(origin):
        raise RuntimeError("Oil interaction fixture disagrees with independent expected snapshot")
    verify_oil(rcon, expected_oil(origin))
    rcon(f"clear {PLAYER}")


def verify_bucket_extraction(rcon, origin: tuple[int, int, int], env: dict[str, str],
                             processes: list[subprocess.Popen], check, evidence: list[dict]) -> None:
    """Exercise exact extraction conservation and renewable creative output."""
    expected = expected_oil(origin)
    selected = {
        "irontanks:copper_tank": (1, False),
        "irontanks:creative_tank": (2, True),
        "buildcraftfactory:tank": (1, False),
    }
    for position, block, _ in fixtures(origin):
        if block not in selected:
            continue
        repeats, renewable = selected[block]
        for i in range(repeats):
            before = read_tank(rcon, position)
            if before != (OIL, BUCKET_MB):
                raise RuntimeError(f"Expected one bucket in {block} before extraction, got {before!r}")
            ensure_running(processes)
            check()
            front = click_tank_with_bucket(rcon, position, origin[1], env, EMPTY_BUCKET)
            wait_until(f"empty bucket filled from {block}", lambda: matching_items(rcon, OIL_BUCKET) == 1,
                       processes, 15, check, poll_interval=0.25)
            if matching_items(rcon, EMPTY_BUCKET) != 0:
                raise RuntimeError(f"{block} duplicated the empty bucket during extraction")
            after = read_tank(rcon, position)
            wanted = before if renewable else EMPTY_TANK
            if after != wanted:
                raise RuntimeError(f"{block} extraction {i + 1}: expected {wanted!r}, found {after!r}")
            if not execute_passed(rcon(f"execute if block {front} minecraft:air")):
                raise RuntimeError(f"Oil spilled outside {block} during extraction")
            evidence.append({"position": position, "block": block, "extraction": i + 1,
                             "extracted_mb": BUCKET_MB, "remaining_mb": after[1]})
        if not renewable:
            # Restore the original persisted specimen using a real oil bucket,
            # not NBT or a fluid command. Keep rejoin read-only.
            front = click_tank_with_bucket(rcon, position, origin[1], env, OIL_BUCKET)
            wait_until(f"refilled {block}", lambda: matching_items(rcon, EMPTY_BUCKET) == 1,
                       processes, 15, check, poll_interval=0.25)
            if (matching_items(rcon, OIL_BUCKET) != 0
                    or not execute_passed(rcon(f"execute if block {front} minecraft:air"))):
                raise RuntimeError(f"Oil refill did not conserve the bucket and world at {position}")
    verify_oil(rcon, expected)
    rcon(f"clear {PLAYER}")
    rcon(f"gamemode creative {PLAYER}")
    if not execute_passed(rcon(f"execute if entity @a[name={PLAYER},gamemode=creative]")):
        raise RuntimeError("Could not restore creative mode after bucket interactions")


def save_world(rcon, directory: Path) -> Path:
    reply = rcon("save-all flush")
    if "saved the game" not in reply.lower():
        raise RuntimeError(f"World save not confirmed: {reply!r}")
    level = directory / WORLD / "level.dat"
    if not level.is_file() or level.stat().st_size == 0:
        raise RuntimeError("Saved world level.dat is missing or empty")
    return level


def write_server_list(directory: Path, address: str) -> None:
    # ServerList uses uncompressed NBT; gzip magic 0x1f is not a tag type.
    def string(value: str) -> bytes:
        encoded = value.encode("utf-8")
        return struct.pack(">H", len(encoded)) + encoded
    def named(name: str, value: str) -> bytes:
        return b"\x08" + string(name) + string(value)
    item = named("name", "Iron Tanks IT16") + named("ip", address) + b"\x01" + string("hidden") + b"\x00\x00"
    data = b"\x0a\x00\x00\x09" + string("servers") + b"\x0a" + struct.pack(">i", 1) + item + b"\x00"
    (directory / "servers.dat").write_bytes(data)


def prepare_directories(base: Path, target: str, port: int, rcon_port: int, password: str) -> tuple[Path, Path]:
    # Only the dedicated IT16 directory is recreated; never run/<generation>/<target>.
    if base.exists():
        shutil.rmtree(base)
    server, client = base / "server", base / "client"
    for directory in (server, client):
        (directory / "logs").mkdir(parents=True)
    (client / "options.txt").write_text(
        "renderDistance:4\nsimulationDistance:5\nmaxFps:20\nenableVsync:false\n"
        "mipmapLevels:0\ngraphicsMode:0\nguiScale:2\nnarrator:0\n"
        "skipMultiplayerWarning:true\njoinedFirstServer:true\nonboardAccessibility:false\n"
        "pauseOnLostFocus:false\nfullscreen:false\n", encoding="utf-8")
    if target.startswith("26.2-"):
        write_server_list(client, f"127.0.0.1:{port}")
    if target == "26.2-neoforge":
        (client / "config").mkdir()
        (client / "config/neoforge-client.toml").write_text("showLoadWarnings = false\n", encoding="utf-8")
    (server / "eula.txt").write_text("eula=true\n", encoding="utf-8")
    (server / "server.properties").write_text("\n".join((
        "server-ip=127.0.0.1", f"server-port={port}", "online-mode=false", "enforce-secure-profile=false",
        "white-list=false", "enforce-whitelist=false", "pause-when-empty-seconds=-1", "max-players=1",
        "spawn-protection=0", "allow-flight=true", "view-distance=5", "simulation-distance=5",
        "gamemode=creative", "force-gamemode=true", "difficulty=peaceful",
        "level-type=minecraft:flat", "level-seed=16",
        "generate-structures=false", f"level-name={WORLD}", "enable-rcon=true",
        f"rcon.port={rcon_port}", f"rcon.password={password}", "motd=Iron Tanks IT16",
    )) + "\n", encoding="utf-8")
    return server, client


def client_environment(target: str, env: dict[str, str], base: Path) -> dict[str, str]:
    """Keep legacy Forge's mapped client jars independent of the live server.

    ForgeGradle's cache contains generated Minecraft jars outside Gradle's
    usual immutable dependency cache. A second userdev launch can regenerate
    them while another JVM is loading classes. In 1.19.2 IT16 the second
    client failed in vanilla SoundBuffer/CrashReportCategory class loading.
    Seed a separate client home before starting either JVM, rather than
    ignoring class-loading errors or treating a retry as success.
    """
    client_env = env.copy()
    if target != "1.19.2-forge":
        return client_env
    home = Path(env.get("GRADLE_USER_HOME") or Path.home() / ".gradle").resolve()
    private = base / ".client-gradle-home"
    private.mkdir()
    for name in ("caches", "wrapper", "init.d"):
        source = home / name
        if source.is_dir():
            shutil.copytree(source, private / name,
                            ignore=shutil.ignore_patterns("*.lock", "*.lck"),
                            ignore_dangling_symlinks=True)
    properties = home / "gradle.properties"
    if properties.is_file():
        shutil.copy2(properties, private / properties.name)
    client_env["GRADLE_USER_HOME"] = str(private.resolve())
    print("IT16: isolated 1.19.2 Forge client Gradle cache from dedicated server", flush=True)
    return client_env


def start_process(command: list[str], log: Path, cwd: Path, env: dict[str, str], **kwargs) -> subprocess.Popen:
    print("START", " ".join(command), flush=True)
    with log.open("wb") as out:
        return subprocess.Popen(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT, start_new_session=True, **kwargs)


def stop_process(process: subprocess.Popen | None) -> None:
    if process is None:
        return
    # Kill the entire owned process group even if its wrapper exited first.
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=15)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def ensure_running(processes: list[subprocess.Popen]) -> None:
    for process in processes:
        if process.poll() is not None:
            raise RuntimeError(f"Minecraft/Gradle process {process.pid} exited prematurely with {process.returncode}")


def wait_until(label: str, predicate, processes: list[subprocess.Popen], timeout: float, check,
               *, poll_interval: float = 2) -> None:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        ensure_running(processes)
        check()
        if predicate():
            return
        time.sleep(poll_interval)
    raise TimeoutError(f"{label}: timed out after {timeout:g}s")


def start_display(base: Path, env: dict[str, str]) -> subprocess.Popen:
    # -displayfd lets Xvfb pick a free display; no hardcoded display or global kill.
    read_fd, write_fd = os.pipe()
    process = None
    try:
        process = start_process(["Xvfb", "-displayfd", str(write_fd), "-screen", "0", "1280x720x24",
                                 "-nolisten", "tcp"], base / "xvfb.log", ROOT, env, pass_fds=(write_fd,))
        os.close(write_fd)
        write_fd = -1
        ready, _, _ = select.select([read_fd], [], [], 20)
        value = os.read(read_fd, 64).decode("ascii").strip() if ready else ""
        if not value.isdecimal() or process.poll() is not None:
            raise RuntimeError("Unable to start private Xvfb display")
        env["DISPLAY"] = f":{value}"
        return process
    except BaseException:
        stop_process(process)
        raise
    finally:
        os.close(read_fd)
        if write_fd != -1:
            os.close(write_fd)


def prepare_graphics(target: str, env: dict[str, str], base: Path) -> None:
    env.update(ALSOFT_DRIVERS="null", LIBGL_ALWAYS_SOFTWARE="1")
    if not target.startswith(("26.3-", "26.4.1-")):
        return
    icd = next((p for p in (Path("/usr/share/vulkan/icd.d/lvp_icd.x86_64.json"),
                            Path("/usr/share/vulkan/icd.d/lvp_icd.json")) if p.is_file()), None)
    if icd is None:
        raise RuntimeError("26.3+ requires Mesa Lavapipe (mesa-vulkan-drivers)")
    env.update(VK_DRIVER_FILES=str(icd), VK_ICD_FILENAMES=str(icd), SDL_VIDEO_DRIVER="x11")
    completed = subprocess.run(["vulkaninfo"], env=env, capture_output=True, text=True, timeout=60)
    evidence = completed.stdout + completed.stderr
    (base / "vulkan-preflight.log").write_text(evidence, encoding="utf-8")
    if completed.returncode or any(ext not in evidence for ext in ("VK_KHR_surface", "VK_KHR_swapchain")):
        raise RuntimeError("Lavapipe cannot initialize Vulkan display/swapchain")


def ui_join(env: dict[str, str], *, retry: bool) -> bool:
    """Real 26.2 UI fallback for the Quick Play title-screen stall seen in BCCE."""
    def xdo(*args: str) -> str:
        return subprocess.run(["xdotool", *args], env=env, check=True, capture_output=True,
                              text=True, timeout=15).stdout
    window = find_client_window(env)
    if window is None:
        return False
    geometry = dict(re.findall(r"^(WIDTH|HEIGHT)=(\d+)$", xdo("getwindowgeometry", "--shell", window), re.M))
    width, height = int(geometry["WIDTH"]), int(geometry["HEIGHT"])
    if width < 320 or height < 240:
        raise RuntimeError(f"Unexpected Minecraft window size: {width}x{height}")
    xdo("windowfocus", "--sync", window)
    if retry:
        for _ in range(2):
            xdo("key", "--clearmodifiers", "Escape")
            time.sleep(1)
    xdo("mousemove", "--window", window, str(width // 2), str(round(height * 0.55)))
    xdo("click", "1")
    time.sleep(2)
    xdo("mousemove", "--window", window, str(width // 2), str(round(height * 0.22)))
    xdo("click", "--repeat", "2", "--delay", "150", "1")
    xdo("key", "--clearmodifiers", "Return")
    return True


def archive_latest(directory: Path, label: str, base: Path) -> None:
    latest = directory / "logs/latest.log"
    if latest.is_file():
        shutil.copy2(latest, base / f"{label}-latest.log")
        latest.unlink()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", action="store_true", help="Print GitHub Actions matrix from the canonical target configuration")
    parser.add_argument("--target", choices=target_ids())
    parser.add_argument("--port", type=int, default=25588)
    parser.add_argument("--rcon-port", type=int, default=25589)
    parser.add_argument("--startup-timeout", type=int, default=800)
    parser.add_argument("--join-timeout", type=int, default=650)
    parser.add_argument("--stable-seconds", type=int, default=30)
    args = parser.parse_args(argv)
    if args.matrix:
        print(json.dumps(matrix(), separators=(",", ":")))
        return 0
    if not args.target:
        parser.error("--target is required unless --matrix is set")
    if args.port == args.rcon_port or not all(1024 <= p <= 65535 for p in (args.port, args.rcon_port)):
        parser.error("Server and RCON ports must be distinct and in 1024..65535")
    if min(args.startup_timeout, args.join_timeout, args.stable_seconds) < 1:
        parser.error("Timeouts and stability duration must be positive")
    if sys.platform != "linux" or not all(shutil.which(tool) for tool in ("Xvfb", "xdotool", "xwininfo")):
        parser.error("IT16 requires Linux, Xvfb, xdotool and xwininfo")

    generation = target_layout(args.target).generation
    launch = ROOT / "builds" / generation
    base = ROOT / "run/it16" / generation / args.target
    password = secrets.token_hex(24)
    server_dir, client_dir = prepare_directories(base, args.target, args.port, args.rcon_port, password)
    rcon = Rcon(args.rcon_port, password, base / "rcon.log")
    server_latest = server_dir / "logs/latest.log"
    client_latest = client_dir / "logs/latest.log"
    flags = ["bash", str(launch / "gradlew"), "--no-daemon", "--console=plain", "--stacktrace",
             "--no-parallel", "--max-workers=1", "-Dorg.gradle.jvmargs=-Xmx2G -Dfile.encoding=UTF-8",
             "-Pci_world_join=true", f"-Pci_world_join_port={args.port}"]
    env = os.environ.copy()
    server = client = display = None
    result = {"test": "IT16", "target": args.target, "success": False, "joins": 0,
              "server_restarts": 0, "verified_blocks": [], "bucket_uses": [], "bucket_extractions": [],
              "oil_before_restart": None, "oil_after_restart": None}
    active_logs: list[Path] = []
    origin = None
    try:
        # Fail before launch if either local port is already in use.
        for port in (args.port, args.rcon_port):
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", port))
        display = start_display(base, env)
        prepare_graphics(args.target, env, base)
        client_env = client_environment(args.target, env, base)
        for attempt in (1, 2):
            server_launch = base / f"server-{attempt}-gradle.log"
            client_launch = base / f"client-{attempt}-gradle.log"
            active_logs = [server_launch, server_latest, client_launch, client_latest]
            def check():
                check_logs([server_launch, server_latest], client_paths=[client_launch, client_latest])
            server = start_process([*flags, f":{args.target}:runServer"], server_launch, launch, env)
            def server_ready() -> bool:
                if not READY.search(read_log(server_latest)):
                    return False
                try:
                    players = online_players(rcon("list"))
                except OSError:
                    # RCON may start just after the server's Done line.
                    return False
                if players:
                    raise RuntimeError("Expected an empty, isolated server before starting the client")
                return True
            wait_until("dedicated server and RCON ready", server_ready,
                       [server, display], args.startup_timeout, check)
            if attempt == 2:
                result["server_restarts"] = 1
            client = start_process([*flags, f":{args.target}:runClient"], client_launch, launch, client_env)
            last_ui = time.monotonic()
            ui_attempts = 0
            def joined() -> bool:
                nonlocal last_ui, ui_attempts
                if JOIN.search(read_log(server_latest)):
                    return PLAYER in online_players(rcon("list"))
                if (args.target.startswith("26.2-") and ui_attempts < 6 and time.monotonic() - last_ui >= 60
                        and GUI_ATLAS.search(read_log(client_latest))):
                    if ui_join(env, retry=ui_attempts > 0):
                        ui_attempts += 1
                        print(f"IT16: 26.2 real UI join attempt {ui_attempts}/6", flush=True)
                    last_ui = time.monotonic()
                return False
            wait_until(f"actual client joined ({attempt}/2)", joined,
                       [server, client, display], args.join_timeout, check)
            # A network login alone is not a graphical-client smoke pass.
            # The BCCE client smoke uses the same real block-atlas marker.
            wait_until("joined client block atlas ready", lambda: bool(BLOCK_ATLAS.search(
                read_log(client_latest) + read_log(client_launch))),
                [server, client, display], 60, check)
            # Require a visible client on the exact X server that supplies real
            # input, in BOTH sessions. Do not mutate the fixture while a client
            # is rendering on some other display (e.g. Loom's nested xvfb-run).
            wait_until("joined client window on IT16 display",
                       lambda: find_client_window(env) is not None,
                       [server, client, display], 60, check)
            print(f"IT16: joined client window visible on {env['DISPLAY']} ({attempt}/2)", flush=True)
            if origin is None:
                origin = parse_position(rcon(f"data get entity {PLAYER} Pos"))
            verify_world(rcon, origin, create=attempt == 1)
            if attempt == 1:
                fill_tanks_with_oil(rcon, origin, env, [server, client, display], check, result["bucket_uses"])
                verify_bucket_extraction(rcon, origin, env, [server, client, display], check,
                                         result["bucket_extractions"])
            else:
                # No bucket, /setblock or fluid mutation is allowed on rejoin.
                reloaded = verify_oil(rcon, expected_oil(origin))
                if reloaded != result["oil_before_restart"]:
                    raise RuntimeError("Reloaded oil differs from the pre-restart snapshot")
            deadline = time.monotonic() + args.stable_seconds
            while time.monotonic() < deadline:
                ensure_running([server, client, display])
                check()
                if PLAYER not in online_players(rcon("list")):
                    raise RuntimeError("Client disconnected during joined-world stability window")
                time.sleep(2)
            ensure_running([server, client, display])
            check()
            verify_world(rcon, origin, create=False)
            snapshot = verify_oil(rcon, expected_oil(origin))
            if attempt == 1:
                result["oil_before_restart"] = snapshot
            else:
                if snapshot != result["oil_before_restart"]:
                    raise RuntimeError("Oil changed after world restart/rejoin")
                result["oil_after_restart"] = snapshot
            ensure_running([server, client, display])
            check()
            result["joins"] = attempt
            result["verified_blocks"] = [{"position": pos, "block": block, "entity": entity}
                                         for pos, block, entity in fixtures(origin)]
            print(f"IT16: join {attempt}/2, all tank block entities and exact oil contents verified, client stable", flush=True)
            stop_process(client)
            client = None
            wait_until("client disconnected", lambda: not online_players(rcon("list")), [server, display], 60, check)
            level = save_world(rcon, server_dir)
            try:
                rcon("stop")
            except (OSError, ConnectionError):
                # /stop may close RCON before its reply, but a clean server exit is mandatory.
                pass
            if server.wait(timeout=90) != 0:
                raise RuntimeError("Dedicated server failed to stop cleanly")
            server = None
            check()
            if not level.is_file():
                raise RuntimeError("World disappeared after server shutdown")
            result["world"] = str(level.relative_to(ROOT))
            # Keep each session's evidence separately and force fresh join/ready markers.
            archive_latest(server_dir, f"server-{attempt}", base)
            archive_latest(client_dir, f"client-{attempt}", base)
        result["success"] = True
        print("PASS IT16: real client filled and drained tanks; exact oil contents survived server save/restart and rejoin", flush=True)
        return 0
    except Exception as exc:
        result["error"] = str(exc)
        if display is not None and display.poll() is None:
            try:
                windows = subprocess.run(["xwininfo", "-root", "-tree"], env=env,
                                         capture_output=True, text=True, timeout=10)
                (base / "x11-windows.log").write_text(windows.stdout + windows.stderr, encoding="utf-8")
            except (OSError, subprocess.TimeoutExpired):
                pass
        print(f"FAIL IT16: {exc}", file=sys.stderr, flush=True)
        for log in active_logs:
            print(f"--- {log} (last 80 lines) ---", file=sys.stderr)
            print("\n".join(read_log(log).splitlines()[-80:]), file=sys.stderr)
        return 1
    finally:
        stop_process(client)
        stop_process(server)
        stop_process(display)
        (base / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())
