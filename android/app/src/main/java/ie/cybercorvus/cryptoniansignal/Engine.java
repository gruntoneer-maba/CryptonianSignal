package ie.cybercorvus.cryptoniansignal;

import android.content.Context;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

import java.io.IOException;
import java.security.GeneralSecurityException;
import java.util.TimeZone;

/** The bridge to the Python package. Slow: never call it on the main thread. */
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

    private static PyObject phone(Context c) {
        return module(c, "phone");
    }

    private static synchronized PyObject module(Context c, String name) {
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(c.getApplicationContext()));
        }
        return Python.getInstance().getModule("cryptonian." + name);
    }

    private static String db(Context c) {
        return c.getDatabasePath("market.sqlite").getAbsolutePath();
    }

    /** The owner's settings, journal and alerts. Separate, so that nothing in it can harm the recording. */
    private static String desk(Context c) {
        return c.getDatabasePath("signals.sqlite").getAbsolutePath();
    }

    /** Everything a screen shows or changes, as JSON. */
    static String view(Context c, String view, String args) {
        return module(c, "app").callAttr("call", db(c), desk(c), view, args).toString();
    }

    /** Fetches the closed candles, works out the signals and sends the emails. Returns the new alerts. */
    static JSONArray look(Context c) throws JSONException, GeneralSecurityException, IOException {
        JSONObject found = new JSONObject(module(c, "watch").callAttr("pass_once", db(c), desk(c), Words.phone(c), TimeZone.getDefault().getID(),
                Settings.mailKey(c), Settings.mailTo(c), Settings.coinbaseKey(c)).toString());
        if (found.optBoolean("drop_key")) {
            Settings.setCoinbaseKey(c, "");
        }
        return found.getJSONArray("alerts");
    }

    /** Follows spot prices until the owner switches it off or the phone says stop. It returns only then. */
    static void watch(Context c, FastWatch phone) {
        module(c, "fast").callAttr("watch", desk(c), Words.phone(c), TimeZone.getDefault().getID(), phone);
    }

    /** Keeps the key only if Coinbase says that it can do nothing but look. Returns "" or a code. */
    static String connectAccount(Context c, String text) throws GeneralSecurityException, IOException {
        try {
            String code = module(c, "account").callAttr("connect", db(c), desk(c), CoinbaseKey.read(text)).toString();
            if (code.isEmpty()) {
                Settings.setCoinbaseKey(c, text);
            }
            return code;
        } catch (CoinbaseKey.Unusable e) {
            return e.getMessage();
        }
    }

    static String refreshAccount(Context c) throws GeneralSecurityException, IOException {
        CoinbaseKey key = Settings.coinbaseKey(c);
        if (key == null) {
            return "KEY_NOT_FOUND";
        }
        String code = module(c, "account").callAttr("refresh", db(c), desk(c), key).toString();
        if (code.equals("KEY_CAN_TRADE")) {
            Settings.setCoinbaseKey(c, "");
        }
        return code;
    }

    /** Asks Coinbase for a coin's order book and past, for the page that is read before buying. Returns "" or a code. */
    static String checkCoin(Context c, String coin) {
        return module(c, "buycheck").callAttr("refresh", desk(c), coin).toString();
    }

    /** Asks Coinbase what every watched coin traded in the last five minutes. It takes ten seconds or more. Returns "" or a code. */
    static String readVolumes(Context c) {
        return module(c, "bursts").callAttr("refresh", desk(c)).toString();
    }

    static void disconnectAccount(Context c) throws GeneralSecurityException, IOException {
        Settings.setCoinbaseKey(c, "");
        module(c, "account").callAttr("disconnect", desk(c));
    }

    static String testMail(Context c) {
        return module(c, "watch").callAttr("test_email", Words.language(c), Settings.mailKey(c), Settings.mailTo(c)).toString();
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
