package ie.cybercorvus.cryptoniansignal;

import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import android.util.Log;

import org.json.JSONException;
import org.json.JSONObject;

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
    private static final String VAULT = "AndroidKeyStore", ALIAS = "email" /* now for all keys; a new name would lose the saved one */, CIPHER = "AES/GCM/NoPadding";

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
        return opened(c, "mail_key");
    }

    /** A null key keeps the saved one. An empty key deletes it. */
    static void setMail(Context c, String to, String key) throws GeneralSecurityException, java.io.IOException {
        prefs(c).edit().putString("mail_to", to).apply();
        if (key != null) {
            keep(c, "mail_key", key);
        }
    }

    /** The owner's view-only Coinbase key, or null. */
    static CoinbaseKey coinbaseKey(Context c) {
        String text = opened(c, "coinbase_key");
        try {
            return text.isEmpty() ? null : CoinbaseKey.read(text);
        } catch (CoinbaseKey.Unusable e) {
            return null;
        }
    }

    /** An empty key deletes it. */
    static void setCoinbaseKey(Context c, String text) throws GeneralSecurityException, java.io.IOException {
        keep(c, "coinbase_key", text);
    }

    /** The weekly backup: folder, its name, salt, rounds, last, tried, problem, told. Empty if it is off. */
    static JSONObject weekly(Context c) {
        try {
            return new JSONObject(prefs(c).getString("weekly", "{}"));
        } catch (JSONException e) {
            return new JSONObject();
        }
    }

    static void setWeekly(Context c, JSONObject s) {
        prefs(c).edit().putString("weekly", s.toString()).apply();
    }

    static void changeWeekly(Context c, String name, Object value) {
        try {
            setWeekly(c, weekly(c).put(name, value));
        } catch (JSONException e) {
            throw new IllegalStateException(e);
        }
    }

    /** The key made from the backup password, or nothing. */
    static String backupKey(Context c) {
        return opened(c, "backup_key");
    }

    static void setBackupKey(Context c, String key) throws GeneralSecurityException, java.io.IOException {
        keep(c, "backup_key", key);
    }

    // Keys are stored encrypted, with a key that Android itself keeps and never shows to the app. -------------
    private static String opened(Context c, String name) {
        String kept = prefs(c).getString(name, "");
        if (kept.isEmpty()) {
            return "";
        }
        try {
            byte[] b = Base64.decode(kept, Base64.NO_WRAP);
            Cipher cipher = Cipher.getInstance(CIPHER);
            cipher.init(Cipher.DECRYPT_MODE, secret(), new GCMParameterSpec(128, b, 0, 12));
            return new String(cipher.doFinal(b, 12, b.length - 12), StandardCharsets.UTF_8);
        } catch (GeneralSecurityException | java.io.IOException | IllegalArgumentException e) {
            Log.w("Settings", name + " can't be opened", e);
            return "";
        }
    }

    private static void keep(Context c, String name, String text) throws GeneralSecurityException, java.io.IOException {
        if (text.isEmpty()) {
            prefs(c).edit().remove(name).apply();
            return;
        }
        Cipher cipher = Cipher.getInstance(CIPHER);
        cipher.init(Cipher.ENCRYPT_MODE, secret());
        byte[] iv = cipher.getIV(), body = cipher.doFinal(text.getBytes(StandardCharsets.UTF_8));
        byte[] all = Arrays.copyOf(iv, iv.length + body.length);
        System.arraycopy(body, 0, all, iv.length, body.length);
        prefs(c).edit().putString(name, Base64.encodeToString(all, Base64.NO_WRAP)).apply();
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
