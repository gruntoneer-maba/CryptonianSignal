package ie.cybercorvus.cryptoniansignal;

import android.content.Context;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONException;
import org.json.JSONObject;

/** The bridge to cryptonian/phone.py. Slow: never call it on the main thread. */
final class Engine {
    private Engine() {}

    static final class State {
        final long last;        // seconds since 1970, or 0 if nothing was ever saved
        final int coins;
        final int days;
        final boolean stalled;

        State(JSONObject j) throws JSONException {
            last = j.isNull("last") ? 0 : j.getLong("last");
            coins = j.getInt("coins");
            days = j.getInt("days");
            stalled = j.getBoolean("stalled");
        }
    }

    private static synchronized PyObject phone(Context c) {
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(c.getApplicationContext()));
        }
        return Python.getInstance().getModule("cryptonian.phone");
    }

    private static String db(Context c) {
        return c.getDatabasePath("market.sqlite").getAbsolutePath();
    }

    static State tick(Context c) throws JSONException {
        return new State(new JSONObject(phone(c).callAttr("tick", db(c), Settings.watchdog(c)).toString()));
    }

    static State state(Context c) throws JSONException {
        return new State(new JSONObject(phone(c).callAttr("state", db(c)).toString()));
    }

    static void save(Context c, String path) {
        phone(c).callAttr("save", db(c), path);
    }

    static boolean watchdogOk(Context c, String url) {
        return phone(c).callAttr("watchdog_ok", url).toBoolean();
    }
}
