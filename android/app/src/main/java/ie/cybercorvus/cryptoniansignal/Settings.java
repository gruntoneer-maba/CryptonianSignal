package ie.cybercorvus.cryptoniansignal;

import android.content.Context;
import android.content.SharedPreferences;

/** The two things the app remembers besides the recording itself. */
final class Settings {
    private Settings() {}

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
}
