plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "jp.m5launcher.relay"
    compileSdk = 35

    defaultConfig {
        applicationId = "jp.m5launcher.relay"
        minSdk = 29 // L2CAP（LE のチャンネル）が使えるのは Android 10 から
        targetSdk = 35
        versionCode = (System.getenv("GITHUB_RUN_NUMBER") ?: "1").toInt()
        versionName = "0.1." + (System.getenv("GITHUB_RUN_NUMBER") ?: "0")
    }

    // 上書きインストールできるよう、どのビルドも同じ鍵で署名する（中身は Android 標準のデバッグ鍵と同じ作り）
    signingConfigs {
        getByName("debug") {
            storeFile = file("debug.keystore")
            storePassword = "android"
            keyAlias = "androiddebugkey"
            keyPassword = "android"
        }
    }

    sourceSets["main"].java.srcDir("../core/src/main/kotlin")

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}
