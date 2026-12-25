package ie.cybercorvus.cryptoniansignal;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.util.Arrays;

import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** What the background work needs to know. The rest of the settings live in signals.sqlite. */
final class Settings {
    private static final String VAULT = "AndroidKeyStore", ALIAS = "email", CIPHER = "AES/GCM/NoPadding";

    private Settings() {}

    // The first two are older than the signals app. Renaming them would stop the recording on an update.
    private static SharedPreferences prefs(Context c) {
        return c.getSharedPreferences("settings", Context.MODE_PRIVATE);
    }

    static boolean recording(Context c) {
        return prefs(c).getBoolean("recording", false);
    }

    static void setRecording(Context c, boolean on) {
        prefs(c).edit().putBoolean("recording", on).apply();
    }

    static String watchdog(Context c) {
        return prefs(c).getString("watchdog", "");
    }

    static void setWatchdog(Context c, String url) {
        prefs(c).edit().putString("watchdog", url).apply();
    }

    static String language(Context c) {
        return prefs(c).getString("language", "");
    }

    static void setLanguage(Context c, String language) {
        prefs(c).edit().putString("language", language).apply();
    }

    static String mailTo(Context c) {
        return prefs(c).getString("mail_to", "");
    }

    /** The email key, or nothing if there is none or the phone can no longer open it. */
    static String mailKey(Context c) {
        String kept = prefs(c).getString("mail_key", "");
        if (kept.isEmpty()) {
            return "";
        }
        try {
            byte[] b = Base64.decode(kept, Base64.NO_WRAP);
            Cipher cipher = Cipher.getInstance(CIPHER);
            cipher.init(Cipher.DECRYPT_MODE, secret(), new GCMParameterSpec(128, b, 0, 12));
            return new String(cipher.doFinal(b, 12, b.length - 12), StandardCharsets.UTF_8);
        } catch (GeneralSecurityException | java.io.IOException | IllegalArgumentException e) {
            Log.w("Settings", "the email key can't be opened", e);
            return "";
        }
    }

    /** A null key keeps the saved one. An empty key deletes it. */
    static void setMail(Context c, String to, String key) throws GeneralSecurityException, java.io.IOException {
        SharedPreferences.Editor e = prefs(c).edit().putString("mail_to", to);
        if (key != null && key.isEmpty()) {
            e.remove("mail_key");
        } else if (key != null) {
            Cipher cipher = Cipher.getInstance(CIPHER);
            cipher.init(Cipher.ENCRYPT_MODE, secret());
            byte[] iv = cipher.getIV(), body = cipher.doFinal(key.getBytes(StandardCharsets.UTF_8));
            byte[] all = Arrays.copyOf(iv, iv.length + body.length);
            System.arraycopy(body, 0, all, iv.length, body.length);
            e.putString("mail_key", Base64.encodeToString(all, Base64.NO_WRAP));
        }
        e.apply();
    }

    private static synchronized SecretKey secret() throws GeneralSecurityException, java.io.IOException {
        KeyStore store = KeyStore.getInstance(VAULT);
        store.load(null);
        SecretKey k = (SecretKey) store.getKey(ALIAS, null);
        if (k == null) {
            KeyGenerator g = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, VAULT);
            g.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build());
            k = g.generateKey();
        }
        return k;
    }
}
