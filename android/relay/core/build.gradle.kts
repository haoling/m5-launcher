import org.jetbrains.kotlin.gradle.dsl.JvmTarget

plugins {
    id("org.jetbrains.kotlin.jvm")
    application
}

java {
    sourceCompatibility = JavaVersion.VERSION_17
    targetCompatibility = JavaVersion.VERSION_17
}

kotlin {
    compilerOptions { jvmTarget.set(JvmTarget.JVM_17) }
}

// PC で試すとき: TCP でつないだ先を Kindle とみなして中継する（kindle/experiments/btrelay/sim_relay.py が使う）
application {
    mainClass.set("jp.m5launcher.relay.PcMainKt")
}
