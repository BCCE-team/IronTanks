# Iron Tanks build generations and source layout

Iron Tanks Community Edition follows the same multi-generation layout used by BuildCraft Community Edition. The repository has five independent Gradle/Stonecutter builds and one layered source tree.

## Build generations

### `legacy`

Targets:

- `1.19.2-forge`
- `1.20.1-forge`

Build root: `builds/legacy`

This generation owns the ForgeGradle targets and has its own Gradle wrapper and Stonecutter controller.

### `modern`

Targets:

- `1.21.1-neoforge`
- `1.21.11-neoforge`

Build root: `builds/modern`

This generation uses a dedicated Gradle 8.8 wrapper and Java 21.

### `26.X`

Targets:

- `26.1.2-neoforge`
- `26.2-neoforge`
- `26.3-neoforge`
- `26.3-fabric`
- `26.4-neoforge`
- `26.4-fabric`

Build root: `builds/26.X`

All 26.X targets use Java 25 and Gradle 9.8.1. The modern and 26.X
build scripts share `build-logic/neoforge-target.gradle` to keep packaging,
localization imports, dependency declarations and output layouts identical.

## Repository layout

```text
build-config/
├─ common.properties
└─ generations.properties

builds/
├─ legacy/
├─ modern/
└─ 26.X/

source-shared/
└─ src/                         code/resources valid everywhere

source-families/
├─ legacy/                      Minecraft-generation implementation
├─ modern/
└─ 26.X/                       26.x resources / native API overrides

source-platforms/
├─ forge/                       Forge registration/capability glue
├─ neoforge/                    NeoForge registration/capability glue
└─ fabric/                      Fabric registration/capability and recipe overrides

version-src/
├─ 1.19.2-forge/
├─ 1.20.1-forge/
├─ 1.21.1-neoforge/             target-only metadata and resources
├─ 1.21.11-neoforge/            client item definitions and migrated recipes
├─ 26.1.2-neoforge/             pack metadata
├─ 26.2-neoforge/               pack metadata
├─ 26.3-neoforge/               pack metadata
├─ 26.3-fabric/                 pack and mod metadata
├─ 26.4-neoforge/               pack metadata and client renderer registry
└─ 26.4-fabric/                 pack and mod metadata
```

Each target is materialized as:

```text
shared + family + platform + target overlay = effective target source tree
```

Later layers override the same logical path from earlier layers. The generated tree lives under the target build directory and is never authoritative source.

## Placement rules

- Put common gameplay, API2 integration, models, recipes and textures in `source-shared`.
- Put broad Minecraft-generation differences in `source-families/<generation>`.
- Put loader imports, event buses, registries, capabilities and loader lifecycle code in `source-platforms/<loader>`.
- Put only irreducible target-specific files in `version-src/<target>`; currently this is loader metadata and `pack.mcmeta`.
- Do not reintroduce full per-version source copies.

The 1.19.2 implementation remains the behaviour reference. Source code may differ across generations/loaders, but player-visible Iron Tanks behaviour should remain equivalent.

## Build commands

Build every generation:

```bash
./build-all.sh
```

Windows PowerShell:

```powershell
./build-all.ps1
```

Build only one generation:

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

Run the active target:

```bash
cd builds/legacy
./gradlew runActiveClient
```

```bash
cd builds/modern
./gradlew runActiveClient
```

```bash
cd builds/26.X
./gradlew runActiveClient
```

List targets and validate the architecture:

```bash
python scripts/validate-stonecutter.py --list-targets
python scripts/validate-stonecutter.py
python scripts/validate-source-families.py
python scripts/verify_port.py
```

## BuildCraft dependency

Established Forge/NeoForge targets resolve BCCE from Modrinth Maven. The shared configuration pins the BCCE Modrinth project ID, while each target pins its exact version number:

```text
maven.modrinth:z3Aj5eOl:8.0.26+<minecraft>+<loader>
```

Forge targets pass the dependency through `fg.deobf(...)`; NeoForge targets use the normal ModDevGradle `implementation` configuration. No locally staged BCCE jar is required. These targets require BCCE `[8.0.24,)` at runtime and build against `8.0.26`.
Fabric 26.3 uses the exact GitHub Release 8.0.30 JAR; both 26.4 targets
use the exact GitHub Release 8.0.34 JAR, with SHA-256 verification.

## Normal tank contract

Ordinary tiered tanks extend native BCCE `BlockTank` and `TileTank` and only
change storage capacities, material hardness and explosion resistance.
They use the original BuildCraft tank column mechanics (liquid/gas balancing,
compatible-fluid checks, fluid containers, pipe capabilities, GUI/comparator
and persistence). Specialized Void/Creative tiers do not join normal columns;
fluid transactions of the Void tank must not delete normal tank contents.
The shared behavior contract is checked in `scripts/tests/test_tank_parity.py`.

## Fabric 26.X targets

The `26.3-fabric` and `26.4-fabric` nodes use `source-platforms/fabric`,
a small platform adapter to the real Fabric 26.X BCCE implementation. It retains all 14
classes, 13 tank types, 14 upgrades, 30 recipes, loot, models and Guide Book
pages from the existing 26.X NeoForge target.

The native BCCE Fabric `TileTank` implements `buildcraft.lib.fluid.FluidStack`
under an inherited 1-tank `IFluidHandler` contract. The addon registers its
three BE types in `FabricStorageLookups` so Fabric's `FluidStorage.SIDED` can
expose the inherited handler to vanilla Fabric pipes, Fabric mods and BCCE.
Upgrade interactions are intercepted by Fabric `UseBlockCallback` because
NeoForge's `onItemUseFirst` does not run and BuildCraft blocks handle normal
right-clicks before vanilla `Item#useOn`.

The Fabric build requires Java 25 and Loom 1.19.7. Each target pins the
exact BCCE GitHub Release version and SHA-256 in `builds/26.X/targets.properties`.
No local BCCE JAR is required.
Run:

```
cd builds/26.X
./gradlew :26.3-fabric:buildAndCollect :26.4-fabric:buildAndCollect
```

The build verifies that the fetched BCCE JAR declares Fabric `buildcraftlib`
for the configured Minecraft version before Java compilation. Fabric recipes
and compatibility tags are shared in the Fabric platform layer, while target
overlays contain loader metadata. The `buildAndCollect` aggregate and its
`buildAllIncludingFabric` alias build all six 26.X targets. The release
pipeline covers all fifteen configured targets.

## Remapped Fabric generations

`fabric-legacy` builds 1.20.1 with Gradle 8.10.2 and Loom 1.8.13; `fabric-modern` builds 1.21.1 and 1.21.11 with Gradle 9.8.1 and Loom Remap 1.18.4. They reuse the legacy/modern source families without changing the existing Forge/NeoForge toolchains. New 26.1.2 and 26.2 Fabric targets use the 26.X generation. Recipe codecs and active resource paths are selected by Minecraft version.
