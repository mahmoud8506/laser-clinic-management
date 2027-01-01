plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.candles.clinic"
    compileSdk = 34

    defaultConfig {
        applicationId = "com.candles.clinic"
        minSdk = 23
        targetSdk = 34
        versionCode = 2
        versionName = "7.16"
    }

    buildTypes {
        release {
            isMinifyEnabled = false
            // نسخة للتثبيت المباشر (sideload) — موقّعة بمفتاح التطوير
            signingConfig = signingConfigs.getByName("debug")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions {
        jvmTarget = "17"
    }
}

dependencies {
    implementation("androidx.appcompat:appcompat:1.7.0")
    implementation("androidx.activity:activity-ktx:1.9.0")
}
