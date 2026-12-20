package ai.qora.mobile.data.storage

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

enum class AppearanceMode(val label: String) {
    SYSTEM("跟随系统"),
    DARK("深色"),
    LIGHT("浅色");

    companion object {
        fun fromStored(value: String?): AppearanceMode =
            entries.firstOrNull { it.name == value } ?: DARK
    }
}

class SecureTokenStore(context: Context) {
    private val appContext = context.applicationContext

    private val prefs: SharedPreferences =
        appContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    private val encryptedPrefs: SharedPreferences? = createEncryptedPrefs()

    var jwtToken: String?
        get() = encryptedPrefs?.getString(KEY_JWT_TOKEN, null)?.takeIf { it.isNotBlank() }
        set(value) {
            val target = encryptedPrefs ?: return
            target.edit().apply {
                if (value.isNullOrBlank()) remove(KEY_JWT_TOKEN)
                else putString(KEY_JWT_TOKEN, value)
            }.apply()
        }

    var serverUrl: String
        get() = prefs.getString(KEY_SERVER_URL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_SERVER_URL, value.trim()).apply()
        }

    var userEmail: String
        get() = prefs.getString(KEY_USER_EMAIL, "").orEmpty()
        set(value) {
            prefs.edit().putString(KEY_USER_EMAIL, value.trim()).apply()
        }

    var refreshIntervalSeconds: Int
        get() = prefs.getInt(KEY_REFRESH_INTERVAL_SEC, DEFAULT_REFRESH_SECONDS)
        set(value) {
            prefs.edit().putInt(KEY_REFRESH_INTERVAL_SEC, value).apply()
        }

    var appearanceMode: AppearanceMode
        get() = AppearanceMode.fromStored(prefs.getString(KEY_APPEARANCE_MODE, null))
        set(value) {
            prefs.edit().putString(KEY_APPEARANCE_MODE, value.name).apply()
        }

    val isSecureStorageAvailable: Boolean
        get() = encryptedPrefs != null

    fun clearSession() {
        jwtToken = null
    }

    private fun createEncryptedPrefs(): SharedPreferences? {
        return try {
            buildEncryptedPrefs()
        } catch (_: Exception) {
            // Keystore keys can be invalidated after backup restore or OS lock changes.
            // Recreate the encrypted file once so the app stays usable and asks to re-login.
            runCatching {
                appContext.deleteSharedPreferences(ENCRYPTED_PREFS_NAME)
                buildEncryptedPrefs()
            }.getOrNull()
        }
    }

    private fun buildEncryptedPrefs(): SharedPreferences {
        val masterKey = MasterKey.Builder(appContext)
            .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
            .build()
        return EncryptedSharedPreferences.create(
            appContext,
            ENCRYPTED_PREFS_NAME,
            masterKey,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM,
        )
    }

    companion object {
        private const val PREFS_NAME = "qora_mobile_prefs"
        private const val ENCRYPTED_PREFS_NAME = "qora_mobile_secure_prefs"
        private const val KEY_JWT_TOKEN = "jwt_token"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_USER_EMAIL = "user_email"
        private const val KEY_REFRESH_INTERVAL_SEC = "refresh_interval_seconds"
        private const val KEY_APPEARANCE_MODE = "appearance_mode"
        const val DEFAULT_REFRESH_SECONDS = 15
    }
}
