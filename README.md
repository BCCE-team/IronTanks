# Iron Tanks Community Edition

Unofficial community-maintained port of Iron Tanks for BuildCraft Community Edition, originally developed by Memesis414 for BCCE.

## Supported versions

- Minecraft 1.19.2 - Forge
- Minecraft 1.20.1 - Forge
- Minecraft 1.20.1 - Fabric
- Minecraft 1.21.1 - NeoForge
- Minecraft 1.21.1 - Fabric
- Minecraft 1.21.11 - NeoForge
- Minecraft 1.21.11 - Fabric
- Minecraft 26.1.2 - NeoForge
- Minecraft 26.1.2 - Fabric
- Minecraft 26.2 - NeoForge
- Minecraft 26.2 - Fabric
- Minecraft 26.3 - NeoForge
- Minecraft 26.3 - Fabric
- Minecraft 26.4.1 - NeoForge
- Minecraft 26.4.1 - Fabric

The addon integrates with BuildCraft API v2 and loader-native fluid capabilities.

## Multi-version build architecture

ITCE mirrors BCCE's current build/source architecture:

- **legacy** build generation — 1.19.2 Forge and 1.20.1 Forge;
- **modern** build generation — 1.21.1 and 1.21.11 NeoForge;
- **26.X** build generation — 26.1.2, 26.2, 26.3, 26.4.1 NeoForge and 26.1.2, 26.2, 26.3, 26.4.1 Fabric

The two remapped Fabric generations (`fabric-legacy` for 1.20.1 and `fabric-modern` for 1.21.x) use independent Loom/Gradle wrappers. All five generations have an independent Gradle wrapper, Stonecutter controller and target matrix under `builds/legacy`, `builds/modern`, or `builds/26.X`.

Targets are assembled from layered source roots:

```text
source-shared
+ source-families/<generation>
+ source-platforms/<loader>
+ version-src/<target>
```

This keeps common Iron Tanks gameplay in one place while isolating loader registration/capability code and Minecraft-generation differences. See [`SOURCE_FAMILIES.md`](SOURCE_FAMILIES.md) for the full layout and build commands.

## Building

All fifteen targets resolve BCCE 8.0.35 automatically. Established Forge and NeoForge targets use Modrinth Maven; Fabric and 26.4.1 NeoForge use exact GitHub Release JARs with SHA-256 verification.

```bash
./build-all.sh
```

Or build one generation directly:

```bash
cd builds/legacy
./gradlew buildAndCollect
```

```bash
cd builds/modern
./gradlew buildAndCollect
```

```bash
cd builds/26.X
./gradlew buildAndCollect
```

All fifteen targets require BCCE 8.0.35 or newer.

### Build Minecraft 26.4.1

**Java 25**, Gradle 9.8.1 and network access to the dependency repositories and GitHub Releases are required. No local BCCE build, path flag or manual JAR installation is necessary for the development compile:

On Windows, install JDK 25 if it is not already installed: `winget install --id EclipseAdoptium.Temurin.25.JDK -e`. The checked-in `builds/26.X/gradle/gradle-daemon-jvm.properties` selects **JDK 25 for the 26.X Gradle daemon**, even when `java -version` in the outer PowerShell session reports Java 21. It does not change the legacy or modern build JVM configuration. Close and reopen the terminal after installing Java 25, then run `./build-all.ps1 assemble` from the repo root. Java 25 must be installed or available through a configured Gradle toolchain; declaring `java.toolchain.languageVersion = 25` alone is not sufficient to load Fabric Loom during Gradle configuration.

```bash
cd /path/to/IronTanks/builds/26.X
./gradlew :26.4.1-fabric:buildAndCollect :26.4.1-neoforge:buildAndCollect
```

The 26.4.1 Fabric and NeoForge targets resolve their exact upstream GitHub Release asset and verify its SHA-256 before compilation. Fabric also validates the Minecraft version and loader metadata. The 26.4.1 NeoForge client overlay registers renderer factories in the new native client registry.

**Fabric 26.X crafting recipes:** Both Fabric targets keep the same 30 shaped recipes
and original inputs/results, but route alternative glass/common-material tags
through `irontanks:compat/*` item tags. Vanilla glass, panes, copper, iron,
gold, diamonds, emeralds, redstone and black dye remain usable without a
third-party materials mod. Recipes that require silver, aluminium, stainless
steel, titanium or tungsten steel use Fabric resource conditions and are
loaded only when the corresponding conventional item tags are available;
`aluminum`/`aluminium`, `stainlesssteel`/`stainless_steel`, and
`tungstensteel`/`tungsten_steel` alternatives are supported. Standard `steel` and
`tungsten` ingots are also accepted in the corresponding recipes on all loaders. This prevents
missing-material recipe registry crashes on minimal Fabric and NeoForge 26.X installations.
NeoForge 26.X uses its own native `neoforge:conditions` and compatibility tags in
`source-platforms/neoforge`; conditional recipes load only when the required optional
materials are actually present. Earlier NeoForge targets retain their existing recipe overlays.
Fabric recipe overrides and compatibility tags are shared in `source-platforms/fabric`; the original alloy tags remain valid.

The produced addon JAR is copied into `build/libs/26.X/<mod-version>/` in the Iron Tanks repository root. To run the game/server, install the matching BCCE Fabric JAR and its runtime dependencies (Fabric API and Team Reborn Energy).

The generation-level `buildAndCollect` and top-level `build-all` include both Fabric and NeoForge targets. `buildAllIncludingFabric` remains an alias. CI and release preflight verify both Fabric JARs.

## Original Iron Tanks normal-tank behavior

The 11 normal tiers (copper through tungstensteel, including obsidian) have **one
and only one difference in fluid gameplay** from the standard BuildCraft tank:
their per-block storage capacity. They extend the native BCCE `BlockTank` and
`TileTank` classes rather than implementing their own transfer engine.

- A vertical stack of compatible normal tiers, or a stack mixed with BuildCraft
  glass tanks, acts as one logical storage column: capacity is the sum of the
  individual capacities. Horizontal adjacency does not merge into one column.
- Water/oil and other liquids settle in the lower tanks; gases fill the top
  tanks first. Each tank still stores its own liquid and persists it to disk.
- Different fluids are not mixed; BCCE's native fluid compatibility and
  balancing determine whether parts of a stack can join.
- Vanilla BuildCraft bucket interactions, GUI, comparator output, fluid-pipe
  compatibility and native capability bridge are all inherited unchanged.
- In-place upgrade items preserve the fluid and block state of the replaced
  tank, without adding additional transfer mechanics.
- Obsidian has higher blast resistance, not a different fluid engine.
- Void and Creative are **special tiers** and do not share their contents with
  regular stacks. They remain independent from the original fluid storage
  behavior; in particular the Void tank cannot consume adjacent tank fluid.

All fifteen targets have source-contract regression tests in
`scripts/tests/test_tank_parity.py`. These tests do not replace in-game
GameTests or real server/client smoke tests.

## Automatically bundled localizations

UI translations, localized Guide Book page text, and the Guide Book language
index are imported **at build time** from
[`BCCE-team/Localizations`](https://github.com/BCCE-team/Localizations), using
only the `irontanks/` subtree. Translations are embedded in every resulting JAR:
no separate language addon is required. This is the same external-localization
strategy used by BCCE itself.

The canonical English (`en_us`) UI and Guide Book resources remain in
`source-shared`, even if the localization repository provides an English file.
The external `irontanks/guide/languages.json` replaces the English-only index
when packaging, so the Guide Book discovers all translated languages. The
staging script checks malformed/duplicate JSON keys, mismatched language lists,
and the exact JAR contents. All generated files and the cloned translation
cache live in ignored `build/` directories.

Normal online builds automatically find a sibling `Localizations` checkout or
fetch/update the external repository at the selected revision (`main` by
default). CI uses an explicit checkout. Offline builds require a cached Git
checkout or local translations.

Override the source/revision in Gradle when needed:

```bash
cd builds/legacy
./gradlew buildAndCollect -PirontanksLocalizationsDir=../../Localizations
# or: -PirontanksLocalizationsRef=<commit-or-branch>
```

An absolute directory is also supported through the environment variable
`IRONTANKS_LOCALIZATIONS_DIR`. Release builds pin the Git commit SHA of the
translation repository once and reuse it for every target.

## Seamless vertical tank columns

Normal Iron Tanks tiers keep BCCE's native block occlusion and the same
`cullface: up`/`cullface: down` end-cap geometry. Stacking ordinary tanks,
including mixed Iron Tanks and BuildCraft tanks, hides the internal top and
bottom faces while leaving the outer end caps and glass-like side textures
visible. The existing `joined_below` texture variants remove the visible side
seam. Void and Creative tanks do not join normal fluid columns; their end
caps retain non-occluding rendering.

## Automated releases

The separate `.github/workflows/publish.yml` is modeled on BCCE's release
pipeline. **Publishing a GitHub Release** with a tag matching
`common.mod.version` (currently `3.0.6`) triggers:

1. Source, version, Gradle wrapper, project and token validation.
2. Pinned localization checkout and parallel builds of `legacy`,
   `modern` and `26.X` generations.
3. Verification that all fifteen released JARs contain the exact external
   translations, Guide Book language index and original English resources.
4. **Sequential** publishing of all fifteen targets in Minecraft-version order to Modrinth, CurseForge and the GitHub Release, with a 60-second gap between uploads.

Regular commits/PRs only run `.github/workflows/ci.yml`: they **never publish**.
A failed build/verification blocks publication. Release targets are declared
explicitly and checked against the Stonecutter target matrices. Both Fabric targets are included.

Before publishing, set these **GitHub Actions repository secrets** under
`Settings → Secrets and variables → Actions`:

- `MODRINTH_TOKEN` — a token with publishing permission for IronTanks.
- `CURSEFORGE_TOKEN` — a token with publishing permission for IronTanks.

The known CurseForge project ID is `1640876`. Modrinth is configured with the
project slug `irontanks-community-edition` from the BCCE download link; the
pipeline checks the project via Modrinth's API before uploading anything.
If its current slug/ID differs, set repository variable `MODRINTH_PROJECT_ID`
to the actual project ID. Required dependency links point to BCCE on both
platforms (`z3Aj5eOl` / `1592400`). `GITHUB_TOKEN` is supplied by GitHub
Actions and requires no extra repository secret.

Do **not** reuse an already published version tag. Update
`common.mod.version`, create the matching tag, and publish its GitHub Release.

## Verification

```bash
python scripts/validate-stonecutter.py
python scripts/validate-source-families.py
python scripts/verify_port.py
python -m unittest discover -s scripts/tests -p test_localization_packaging.py -v
python -m unittest discover -s scripts/tests -p test_tank_parity.py -v
```

Production CI also builds every target and verifies localization bytes inside
each JAR against the checked-out translation repository.

### IT16: real client world join

CI runs a separate, blocking IT16 job for every configured Minecraft/loader target.
It launches the normal pinned BuildCraft + Iron Tanks `runServer` and `runClient`
profiles in separate disposable directories. A graphical client under Xvfb must
log in to the local dedicated server and render its block atlas; RCON verifies
all 13 Iron Tanks block types, their three block entity registrations, a vertical
iron tank stack and the BuildCraft tank in the live world. The actual graphical
client switches to survival and right-clicks every fixture with a real BuildCraft
cool oil bucket. Read-only RCON inventory probes require the filled bucket to
be consumed and exactly one empty bucket to be returned. The native tank data
must contain exactly 1,000 mB of `buildcraftenergy:oil` per bucket (including the
creative tank and original BuildCraft tank). The upper iron tank deposits its
bucket into the lower tank, so the stack stores 2,000 mB in total. The void tank
must first receive oil and then discard it. The client also extracts and refills
ordinary Iron Tanks and BuildCraft tanks, and takes two buckets from the Creative
tank without reducing its stored oil. No test writes fluid NBT directly.
After a stable session, the server saves and stops cleanly, restarts the same
world and the actual client joins again. The existing tanks and exact oil
contents must still be present, without recreating or refilling them. Both
pre-restart and post-rejoin fluid snapshots and each completed bucket interaction
are recorded in `result.json`. The test fails on a startup/join timeout, crash,
disconnect, resource/model error, failed bucket/world probe, fluid loss,
duplication, substitution or unsuccessful save/restart.

To run a single target locally on Linux (with the corresponding game/Gradle JDKs,
Xvfb, xdotool, xwininfo (`x11-utils`), `flite1-dev` and Mesa drivers; 26.3+ also needs `mesa-vulkan-drivers` and
`vulkan-tools`):

```bash
python scripts/ci-it16-world-join.py --target 1.20.1-forge
# If needed, use --port and --rcon-port to select unused loopback ports.
python -m unittest discover -s scripts/tests -p test_it16_world_join.py -v
```

Only `run/it16/<generation>/<target>/` is reset by the harness. Ordinary
`run/<generation>/<target>/` developer worlds are not touched. Each invocation
writes per-session logs, RCON probe evidence and `result.json`; CI retains the
same diagnostics on failure, including the private X11 window tree. The 1.19.2 Forge
client uses a separate seeded Gradle home to avoid sharing mutable mapped Minecraft
JARs with the running dedicated server. The runtime matrix is generated from the existing
Stonecutter configuration, so new supported targets automatically receive IT16.
IT16 does not add optional JEI/Jade or other third-party mods; it verifies the
required BuildCraft + Iron Tanks runtime rather than BCCE's full modpack profile.

## License

Iron Tanks Community Edition is distributed under the MIT License, preserving the licensing of the original Iron Tanks project. See `LICENSE.txt` and `NOTICE.md`.

## Complete Fabric build matrix

All seven Fabric targets compile against BCCE 8.0.35 GitHub Release JARs with SHA-256 pins. Older Fabric uses official mappings and `remapJar`; 26.x uses the named production JAR. All 30 recipes and 13 tank types retain their original progression, including steel/tungsten alternatives.

```bash
./build-all.sh buildAndCollect
```

Use Java 17 for the legacy Fabric build and Java 25 to launch modern Loom (the 1.21.x Java compile/run toolchain is Java 21).
