package io.github.autumnzen.bilidownloader.security

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import io.github.autumnzen.bilidownloader.domain.SessionStore
import io.github.autumnzen.bilidownloader.domain.model.LoginMethod
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

class KeystoreSessionStore(context: Context) : SessionStore {
    private val prefs = context.getSharedPreferences("secure_session", Context.MODE_PRIVATE)

    override suspend fun saveCookie(cookie: String, method: LoginMethod) {
        require(cookie.isNotBlank())
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.ENCRYPT_MODE, key())
        prefs.edit()
            .putString(KEY_COOKIE, Base64.encodeToString(cipher.doFinal(cookie.toByteArray()), Base64.NO_WRAP))
            .putString(KEY_IV, Base64.encodeToString(cipher.iv, Base64.NO_WRAP))
            .putString(KEY_METHOD, method.name)
            .apply()
    }

    override suspend fun readCookie(): String? = runCatching {
        val payload = prefs.getString(KEY_COOKIE, null) ?: return null
        val iv = prefs.getString(KEY_IV, null) ?: return null
        val cipher = Cipher.getInstance(TRANSFORMATION)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(iv, Base64.NO_WRAP)))
        String(cipher.doFinal(Base64.decode(payload, Base64.NO_WRAP)))
    }.getOrNull()

    override suspend fun clear() {
        prefs.edit().clear().apply()
    }

    override suspend fun loginMethod(): LoginMethod? = prefs.getString(KEY_METHOD, null)
        ?.let { runCatching { LoginMethod.valueOf(it) }.getOrNull() }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setRandomizedEncryptionRequired(true)
                    .build()
            )
            generateKey()
        }
    }

    private companion object {
        const val ALIAS = "bili_session_v1"
        const val TRANSFORMATION = "AES/GCM/NoPadding"
        const val KEY_COOKIE = "cookie_ciphertext"
        const val KEY_IV = "cookie_iv"
        const val KEY_METHOD = "login_method"
    }
}
