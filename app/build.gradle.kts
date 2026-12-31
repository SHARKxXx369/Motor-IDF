plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "mx.cesar.idfprueba"
    compileSdk = 35
    defaultConfig {
        applicationId = "mx.cesar.idfprueba"
        minSdk = 29
        // >= 29 a propósito: así aplica la restricción W^X que queremos probar.
        targetSdk = 35
        versionCode = 4
        versionName = "1.0"
        ndk { abiFilters += "arm64-v8a" }
    }
    // proot debe quedar como archivo real en nativeLibraryDir para poder ejecutarlo.
    packaging { jniLibs { useLegacyPackaging = true } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
