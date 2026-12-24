pluginManagement {
    repositories {
        google()
        mavenCentral()
        gradlePluginPortal()
    }
    plugins {
        id("com.android.application") version "8.7.3"
        id("org.jetbrains.kotlin.android") version "2.1.21"
        id("org.jetbrains.kotlin.jvm") version "2.1.21"
    }
}
dependencyResolutionManagement {
    repositories {
        google()
        mavenCentral()
    }
}
rootProject.name = "m5-relay"
include(":core")
// PC でつなぐ部分（core）だけ試すときは、Android SDK の無いところでも動くよう app を外せる
if (System.getenv("RELAY_CORE_ONLY") == null) include(":app")
