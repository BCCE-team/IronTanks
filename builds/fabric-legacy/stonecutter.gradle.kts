import java.util.Properties

plugins {
    id("dev.kikugie.stonecutter")
}

// Stage one localization snapshot before any target processes its resources.
apply(from = rootProject.file("../../build-logic/localizations.gradle"))

val targetConfiguration = Properties().apply {
    rootProject.file("targets.properties").inputStream().use { load(it) }
}

stonecutter active "1.20.1-fabric" /* [SC] DO NOT EDIT */

stonecutter {
    parameters {
        val target = node.metadata.project
        val loader = target.substringAfterLast('-')
        constants += listOf(
            "forge" to (loader == "forge"),
            "neoforge" to (loader == "neoforge"),
            "fabric" to (loader == "fabric"),
            "legacy" to true,
            "modern" to false,
            "mc_26_x" to false,
        )
    }
}

val targets = targetConfiguration.getProperty("targets")
    ?.split(',')?.map(String::trim)?.filter(String::isNotEmpty)
    ?: error("Missing non-empty targets in targets.properties")

// Every configured Fabric target is a release target.
tasks.register("buildAndCollect") {
    group = "build"
    description = "Build the remapped Fabric release targets and collect jars"
    dependsOn(targets.map { target -> ":$target:buildAndCollect" })
}

// Preserve the existing developer command as a backward-compatible alias.
tasks.register("buildAllIncludingFabric") {
    group = "build"
    description = "Alias for buildAndCollect"
    dependsOn("buildAndCollect")
}

val activeProject = stonecutter.current!!.project
fun activeTask(name: String) = ":$activeProject:$name"

tasks.register("runActiveClient") {
    group = "stonecutter"
    dependsOn(activeTask("runClient"))
}

tasks.register("runActiveServer") {
    group = "stonecutter"
    dependsOn(activeTask("runServer"))
}
