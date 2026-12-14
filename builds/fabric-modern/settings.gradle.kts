import java.util.Properties

pluginManagement {
    repositories {
        maven("https://maven.fabricmc.net/")
        maven("https://maven.fabricmc.net/") {
            name = "FabricMC"
            content { includeGroupByRegex("net\\.fabricmc(\\..*)?") }
        }
        mavenCentral()
        gradlePluginPortal()
        maven("https://maven.kikugie.dev/releases") { name = "KikuGie Releases" }
        maven("https://maven.kikugie.dev/snapshots") { name = "KikuGie Snapshots" }
        maven("https://maven.neoforged.net/releases") { name = "NeoForge" }
    }
    resolutionStrategy {
        eachPlugin {
            if (requested.id.id == "net.fabricmc.fabric-loom") {
                val version = requested.version ?: error("Fabric Loom requires an explicit version")
                useModule("net.fabricmc:fabric-loom:$version")
            }
        }
    }
}

plugins {
    id("org.gradle.toolchains.foojay-resolver-convention") version "1.0.0"
    id("dev.kikugie.stonecutter") version "0.7.11"
}

val repositoryRoot = file("../..").canonicalFile
val commonConfiguration = Properties().apply {
    repositoryRoot.resolve("build-config/common.properties").inputStream().use { load(it) }
}
val targetConfiguration = Properties().apply {
    file("targets.properties").inputStream().use { load(it) }
}

fun property(key: String): String =
    targetConfiguration.getProperty(key)?.trim()?.takeIf { it.isNotEmpty() }
        ?: commonConfiguration.getProperty(key)?.trim()?.takeIf { it.isNotEmpty() }
        ?: error("Missing required property '$key' in fabric-modern target configuration")

val targets = property("targets").split(',').map(String::trim).filter(String::isNotEmpty)

stonecutter {
    kotlinController = true
    create(rootProject) {
        for (targetId in targets) {
            val loader = targetId.substringAfterLast('-')
            version(targetId, property("target.$targetId.deps.minecraft"))
                .buildscript("build.$loader.gradle")
        }
        vcsVersion = property("vcsTarget")
    }
}

rootProject.name = "IronTanks-fabric-modern"
