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
        versionCode = 7
        versionName = "1.3"
        ndk { abiFilters += "arm64-v8a" }
    }
    // Firma fija: la llave llega del secret FIRMA_BASE64 y nunca se guarda en el repo.
    // La contraseña no es secreta; lo que se protege es el archivo de la llave.
    val llave = System.getenv("FIRMA_ARCHIVO")
    if (llave != null) {
        signingConfigs.getByName("debug") {
            storeFile = file(llave)
            storePassword = "android"
            keyAlias = "idf"
            keyPassword = "android"
        }
    }
    // proot debe quedar como archivo real en nativeLibraryDir para poder ejecutarlo.
    packaging { jniLibs { useLegacyPackaging = true } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }
}
