import java.util.Properties

plugins {
    id("dev.kikugie.stonecutter")
}

// Stage one localization snapshot before any target processes its resources.
apply(from = rootProject.file("../../build-logic/localizations.gradle"))

val targetConfiguration = Properties().apply {
    rootProject.file("targets.properties").inputStream().use { load(it) }
}

stonecutter active "1.21.11-neoforge" /* [SC] DO NOT EDIT */

stonecutter {
    parameters {
        val target = node.metadata.project
        val loader = target.substringAfterLast('-')
        constants += listOf(
            "forge" to (loader == "forge"),
            "neoforge" to (loader == "neoforge"),
            "legacy" to false,
            "modern" to true,
        )
    }
}

val targets = targetConfiguration.getProperty("targets")
    ?.split(',')?.map(String::trim)?.filter(String::isNotEmpty)
    ?: error("Missing non-empty targets in targets.properties")

tasks.register("buildAndCollect") {
    group = "build"
    description = "Build every modern Iron Tanks target and collect release jars"
    dependsOn(targets.map { target -> ":$target:buildAndCollect" })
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
