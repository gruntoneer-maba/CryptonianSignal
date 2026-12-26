package ie.cybercorvus.cryptoniansignal;

import android.content.Context;
import android.net.ConnectivityManager;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

/**
 * Keeps the live watch on spot prices running, in cryptonian/fast.py. It lives inside the recorder's service, but on a thread
 * and a wake lock of its own, so that nothing here can delay or stop the recording. Every ten minutes the recorder's alarm calls
 * {@link #ensure}, which starts the watch again if Android or an error ended it.
 */
public final class FastWatch {
    private static final String TAG = "Fast";
    private static final long HOLD = 2 * 60_000L;      // renewed every few seconds, so a watch that hangs lets the phone sleep
    private static final long HANGS = 3 * 60_000L;     // awake for this long without a sign of life
    private static final long POKE = 60_000L;          // awake for this long after each alarm, to try the network again
    private static FastWatch current;

    private final Context context;
    private final PowerManager power;
    private final PowerManager.WakeLock lock;
    private volatile long beat = SystemClock.uptimeMillis();
    private volatile boolean stopped;

    private FastWatch(Context c) {
        context = c.getApplicationContext();
        power = context.getSystemService(PowerManager.class);
        lock = power.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "cryptonian:fast");
        lock.setReferenceCounted(false);
    }

    /** Whether it is wanted is written in the owner's settings, which only Python reads. If not, the thread ends at once. */
    static synchronized void ensure(Context c) {
        if (current != null && !current.stopped && SystemClock.uptimeMillis() - current.beat < HANGS) {
            current.lock.acquire(POKE);
            return;
        }
        stop();
        FastWatch w = new FastWatch(c);
        current = w;
        w.lock.acquire(POKE);
        new Thread(w::run, "fast").start();
    }

    static synchronized void stop() {
        if (current != null) {
            current.stopped = true;
            current = null;
        }
    }

    private void run() {
        try {
            Engine.watch(context, this);
        } catch (Exception | LinkageError e) {      // the next alarm starts it again
            Log.e(TAG, "the watch failed", e);
        } finally {
            stopped = true;
            hold(false);
        }
    }

    // Called from Python ------------------------------------------------------------------------------
    public boolean go() {
        beat = SystemClock.uptimeMillis();
        return !stopped;
    }

    public boolean online() {
        return context.getSystemService(ConnectivityManager.class).getActiveNetwork() != null;
    }

    public boolean metered() {
        return context.getSystemService(ConnectivityManager.class).isActiveNetworkMetered();
    }

    public void hold(boolean on) {
        if (on) {
            lock.acquire(HOLD);
        } else if (lock.isHeld()) {
            lock.release();
        }
    }

    public int asleep() {
        return power.isDeviceIdleMode() ? 2 : power.isInteractive() ? 0 : 1;
    }

    public void alert(String key, String title, String text, boolean quiet, String route) {
        RecorderService.spike(context, key, title, text, quiet, route);
        Log.i(TAG, "alert " + key.split(":")[0]);
    }
}
