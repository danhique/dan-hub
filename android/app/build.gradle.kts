plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

// Versão vem do GitHub Actions (número da execução); localmente usa 1 / 0.2.0
val vCode = (System.getenv("DANHUB_VERSION_CODE") ?: "1").toInt()
val vName = System.getenv("DANHUB_VERSION") ?: "0.2.0"

android {
    namespace = "app.danhub"
    compileSdk = 34

    defaultConfig {
        applicationId = "app.danhub"
        minSdk = 21
        targetSdk = 34
        versionCode = vCode
        versionName = vName
    }

    signingConfigs {
        create("release") {
            val ks = System.getenv("DANHUB_KEYSTORE")
            if (ks != null && file(ks).exists()) {
                storeFile = file(ks)
                storePassword = System.getenv("DANHUB_KEYSTORE_PASSWORD")
                keyAlias = System.getenv("DANHUB_KEY_ALIAS") ?: "danhub"
                keyPassword = System.getenv("DANHUB_KEYSTORE_PASSWORD")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            val rel = signingConfigs.getByName("release")
            signingConfig = if (rel.storeFile != null) rel else signingConfigs.getByName("debug")
        }
    }
    buildFeatures { buildConfig = true }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
    lint { abortOnError = false; checkReleaseBuilds = false }
}

dependencies {
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
}
