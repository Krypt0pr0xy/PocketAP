import java.net.URI
import java.security.MessageDigest
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

// Release signing key (not in git): keystore.properties next to settings.gradle.kts
val signing = Properties().apply {
    val f = rootProject.file("keystore.properties")
    if (f.exists()) f.inputStream().use { load(it) }
}
// -PselfUpdate (scripts/publish-apk.sh): build that updates itself from the "apk" branch on
// GitHub (adds REQUEST_INSTALL_PACKAGES, see update/Updater.kt).
val selfUpdate = providers.gradleProperty("selfUpdate").map { it != "false" }.getOrElse(false)

android {
    namespace = "com.pocketap"
    compileSdk = 35
    ndkVersion = "27.0.12077973"

    defaultConfig {
        applicationId = "com.pocketap"
        minSdk = 29
        targetSdk = 35
        versionCode = 23
        versionName = "0.6.11"
        ndk { abiFilters += listOf("arm64-v8a", "armeabi-v7a", "x86_64") }
        externalNativeBuild { cmake { arguments += "-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON" } }
        manifestPlaceholders["buildId"] = providers.gradleProperty("buildId").getOrElse("0")
    }

    signingConfigs {
        create("release") {
            if (signing.isNotEmpty()) {
                storeFile = rootProject.file(signing.getProperty("storeFile"))
                storePassword = signing.getProperty("storePassword")
                keyAlias = signing.getProperty("keyAlias")
                keyPassword = signing.getProperty("keyPassword")
            }
        }
    }
    if (selfUpdate) sourceSets["release"].manifest.srcFile("src/selfupdate/AndroidManifest.xml")
    // the same web GUI as the Linux edition (repo folder webui/), served by the app's web server
    sourceSets["main"].assets.srcDir(layout.buildDirectory.dir("generated/webassets"))

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
            signingConfig = if (signing.isNotEmpty()) signingConfigs.getByName("release") else signingConfigs.getByName("debug")
        }
    }
    // librtlsdr + libusb for the rtl_tcp server (app/src/main/cpp)
    externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt"); version = "3.22.1" } }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    buildFeatures { compose = true }
    testOptions {
        unitTests.isReturnDefaultValues = true
        unitTests.isIncludeAndroidResources = true
        unitTests.all {
            it.systemProperty("roborazzi.test.record", "true")
            it.systemProperty("roborazzi.record.filePathStrategy", "relativePathFromRoborazziContextOutputDirectory")
            it.maxHeapSize = "2g"
        }
    }
}

kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }

dependencies {
    val bom = platform("androidx.compose:compose-bom:2024.09.03")
    implementation(bom)
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.2")
    implementation("androidx.lifecycle:lifecycle-runtime-ktx:2.8.6")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.8.6")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.8.1")
    implementation("com.google.zxing:core:3.5.3")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.13")
    testImplementation("androidx.test:core:1.5.0")
    testImplementation("androidx.test.ext:junit:1.1.5")
    testImplementation(bom)
    testImplementation("androidx.compose.ui:ui-test-junit4")
    testImplementation("io.github.takahirom.roborazzi:roborazzi:1.29.0")
    testImplementation("io.github.takahirom.roborazzi:roborazzi-compose:1.29.0")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}

val copyWebUi by tasks.registering(Sync::class) {
    from(rootProject.file("webui"))
    into(layout.buildDirectory.dir("generated/webassets/webui"))
}
tasks.named("preBuild") { dependsOn(copyWebUi) }

// ---------------------------------------------------------------- Reticulum (Python via Chaquopy)
// RNS and LXMF run unmodified in an embedded Python (separate process, service/MeshService.kt).
// Python 3.11: the newest version with all three ABIs. Pure-Python crypto of RNS, no pip, no build Python.
chaquopy {
    defaultConfig {
        version = "3.11"
        pyc { src = false }
    }
    sourceSets { getByName("main") { srcDir(layout.buildDirectory.dir("generated/python")) } }
}

val pyWheels = mapOf(
    "rns-1.6.2-py3-none-any.whl" to "37257114f991c6d7717c94a4969dc549e46d1d1635f1c83e9d03065ddb200e16",
    "lxmf-1.3.2-py3-none-any.whl" to "4246d790d9c06ef695e0d3d2d13238f0f2b8b5cec9b80f5e10db88047569e8f9",
)
val fetchWheels by tasks.registering {
    val dir = layout.buildDirectory.dir("pywheels")
    outputs.dir(dir)
    doLast {
        val d = dir.get().asFile.apply { mkdirs() }
        for ((name, sha) in pyWheels) {
            val f = File(d, name)
            fun ok(): Boolean = f.exists() && MessageDigest.getInstance("SHA-256").digest(f.readBytes())
                .joinToString("") { b -> "%02x".format(b) } == sha
            if (!ok()) {
                val pkg = name.substringBefore('-')
                URI("https://files.pythonhosted.org/packages/py3/${pkg[0]}/$pkg/$name").toURL()
                    .openStream().use { i -> f.outputStream().use { o -> i.copyTo(o) } }
                check(ok()) { "SHA-256 von $name stimmt nicht" }
            }
        }
    }
}
val pythonSources by tasks.registering(Sync::class) {
    dependsOn(fetchWheels)
    pyWheels.keys.forEach { from(zipTree(layout.buildDirectory.file("pywheels/$it"))) { include("RNS/**", "LXMF/**") } }
    from(rootProject.file("linux/pocketapd/mesh.py")) { rename { "pocketap_mesh.py" } }
    exclude("**/__pycache__/**", "RNS/Utilities/rnsh/**", "RNS/Utilities/rngit/**")
    into(layout.buildDirectory.dir("generated/python"))
}
tasks.named("preBuild") { dependsOn(pythonSources) }
tasks.matching { it.name.startsWith("merge") && it.name.endsWith("PythonSources") }.configureEach { dependsOn(pythonSources) }
