# Qora Mobile (Android Native)

Pure native Android client for Qora built with **Kotlin + Jetpack Compose + Material 3** (no WebView).

## Tech Stack
- Kotlin 2.1.0 + Compose Compiler Plugin + Kotlin Serialization 1.7.3
- Android Gradle Plugin 8.7.3 (`minSdk = 26`, `targetSdk = 35`, `compileSdk = 35`)
- Jetpack Compose Material 3 (Compose BOM `2024.12.01`) + Navigation Compose `2.8.5`
- OkHttp 4.12.0 + Kotlin Coroutines 1.9.0
- `androidx.security:security-crypto:1.1.0-alpha06` (`EncryptedSharedPreferences` + `MasterKey`)
- Native Android `NsdManager` (`_qora._tcp.`) LAN service discovery
- Pure Compose `Canvas` equity curves with touch drag inspection

## How to Build
This project was authored on a Mac without Android SDK or Gradle installed, so it has not been compiled in this environment.

On a machine with **Android Studio (Ladybug or newer)** and **Android SDK 35**:
1. Open `/Users/zhangyun/workspace/nofx/mobile/android` in Android Studio.
2. Let Gradle sync (Android Studio will download AGP 8.7.3, Kotlin 2.1.0, and dependencies; run `gradle wrapper` if building from CLI without Studio).
3. Run the `app` configuration on an Android 8.0+ (`minSdk = 26`) device or emulator.
4. Before distributing a release APK/AAB, configure signing and launcher icons under `app/src/main/res/mipmap-*`.

## Network Security Note
`app/src/main/res/xml/network_security_config.xml` defaults to HTTPS-only (`cleartextTrafficPermitted="false"`) and permits cleartext HTTP for `localhost`, `127.0.0.1`, `10.0.2.2`, `*.local`, `*.lan`, `*.home.arpa`, and `*.ts.net`.
Because Android's `network_security_config` XML does not support CIDR ranges (`192.168.0.0/16` or `100.64.0.0/10`), if you connect over plain HTTP using a raw IPv4 address (e.g., `http://192.168.1.10:8080`), either use HTTPS, use an mDNS `.local` hostname, or add that specific `<domain includeSubdomains="false">` entry to `network_security_config.xml`.
