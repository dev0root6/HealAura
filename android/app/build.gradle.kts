plugins {
    id("com.android.application")
}

// The signing key lives outside the project. Updates only install over the app
// when they are signed with the same key, so keep a backup of that folder.
val signingDir = file(System.getenv("HEALAURA_SIGNING_DIR") ?: "${System.getProperty("user.home")}/HealAura-signing")

android {
    namespace = "app.vercel.healaura"
    compileSdk = 36

    defaultConfig {
        applicationId = "app.vercel.healaura"
        minSdk = 24
        targetSdk = 36
        versionCode = 2
        versionName = "1.0.1"
    }

    val key = signingDir.resolve("healaura.jks")
    if (key.exists()) {
        signingConfigs.create("release") {
            storeFile = key
            storePassword = signingDir.resolve("password.txt").readText().trim()
            keyAlias = "healaura"
            keyPassword = storePassword
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = signingConfigs.findByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
}

dependencies {
    implementation("com.google.androidbrowserhelper:androidbrowserhelper:2.8.0")
}
