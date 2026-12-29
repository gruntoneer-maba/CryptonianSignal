package ie.cybercorvus.cryptoniansignal;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.os.Build;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.text.format.DateFormat;
import android.util.Log;

import org.json.JSONArray;
import org.json.JSONObject;

import java.util.Date;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.atomic.AtomicLong;

/** Keeps the app alive. Each time it is woken it saves one round of quotes, then looks for signals. */
public class RecorderService extends Service {
    private static final String TAG = "Recorder";
    private static final int ONGOING = 1, WARNING = 2, ALERT = 3;
    private static final long LONGEST_PASS = 5 * 60_000L, LONGEST_LOOK = 4 * 60_000L;
    private static PowerManager.WakeLock awake;
    private static final AtomicLong looking = new AtomicLong();  // when the running look began, or 0

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final AtomicBoolean busy = new AtomicBoolean();

    static void start(Context c) {
        lock(c).acquire(LONGEST_PASS);  // the phone may sleep again before the service starts
        try {
            c.startForegroundService(new Intent(c, RecorderService.class));
        } catch (IllegalStateException e) {  // Android refused a start from the background
            Log.w(TAG, "could not start", e);
            warn(c);
            release(c);
        }
    }

    static void stop(Context c) {
        FastWatch.stop();
        c.stopService(new Intent(c, RecorderService.class));
        c.getSystemService(NotificationManager.class).cancel(WARNING);
    }

    private static synchronized PowerManager.WakeLock lock(Context c) {
        if (awake == null) {
            awake = c.getApplicationContext().getSystemService(PowerManager.class)
                    .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "cryptonian:pass");
            awake.setReferenceCounted(false);
        }
        return awake;
    }

    private static void release(Context c) {
        PowerManager.WakeLock l = lock(c);
        if (l.isHeld()) {
            l.release();
        }
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int id) {
        Notification n = ongoing(this, Words.in(this).getString(R.string.starting));
        try {
            if (Build.VERSION.SDK_INT >= 34) {
                startForeground(ONGOING, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
            } else {
                startForeground(ONGOING, n);
            }
        } catch (IllegalStateException e) {  // Android revived the app but does not let it run; the next alarm tries again
            Log.w(TAG, "not allowed to run", e);
            warn(this);
            release(this);
            stopSelf();
            return START_NOT_STICKY;
        }
        WakeReceiver.schedule(this);
        if (busy.compareAndSet(false, true)) {
            worker.execute(this::pass);
        }
        return START_STICKY;
    }

    private void pass() {
        Engine.State s = null;
        try {
            s = Engine.tick(this);
        } catch (Exception | LinkageError e) {  // whatever goes wrong, the next pass must still run
            Log.e(TAG, "pass failed", e);
        }
        final Engine.State result = s;
        main.post(() -> {
            busy.set(false);
            if (Settings.recording(this)) {
                show(result);
                look(getApplicationContext());
                FastWatch.ensure(this);
            }
            release(this);
        });
    }

    /**
     * Signals and alerts come after the recording, on a thread and a wake lock of their own. Whatever happens here,
     * the next round of quotes is saved on time. A look that hangs is given up after a while and a new one may start.
     */
    private static void look(Context c) {
        long now = SystemClock.elapsedRealtime(), began = looking.get();
        if (began != 0 && now - began < 2 * LONGEST_LOOK || !looking.compareAndSet(began, now)) {
            return;
        }
        PowerManager.WakeLock l = c.getSystemService(PowerManager.class).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "cryptonian:look");
        l.acquire(LONGEST_LOOK);
        new Thread(() -> {
            try {
                JSONArray found = Engine.look(c);
                for (int i = 0; i < found.length(); i++) {
                    JSONObject a = found.getJSONObject(i);
                    alert(c, a.getString("key"), a.getString("title"), a.getString("body"), a.getBoolean("quiet"), a.optString("route"));
                }
                Log.i(TAG, "look finished, new alerts: " + found.length());
                Backup.ifDue(c, true);
            } catch (Exception | LinkageError e) {
                Log.e(TAG, "look failed", e);
            } finally {
                looking.compareAndSet(now, 0);
                if (l.isHeld()) {
                    l.release();
                }
                c.sendBroadcast(new Intent(EnginePlugin.REFRESH).setPackage(c.getPackageName()));
            }
        }, "look").start();
    }

    static void alert(Context c, String key, String title, String text, boolean quiet, String route) {
        c.getSystemService(NotificationManager.class).notify(key, ALERT, build(c, quiet ? "alerts_quiet" : "alerts",
                quiet ? R.string.channel_alerts_quiet : R.string.channel_alerts, quiet ? NotificationManager.IMPORTANCE_LOW : NotificationManager.IMPORTANCE_HIGH,
                title, text, route).setStyle(new Notification.BigTextStyle().bigText(text)).setShowWhen(true).setAutoCancel(true).build());
    }

    /** A spike, unusual volume, or a reason to sell a coin the owner bought. It opens its own screen, and has a sound of its own in Android's settings. */
    static void spike(Context c, String key, String title, String text, boolean quiet, String route) {
        c.getSystemService(NotificationManager.class).notify(key, ALERT, build(c, quiet ? "alerts_quiet" : "spikes",
                quiet ? R.string.channel_alerts_quiet : R.string.channel_spikes, quiet ? NotificationManager.IMPORTANCE_LOW : NotificationManager.IMPORTANCE_HIGH,
                title, text, route).setStyle(new Notification.BigTextStyle().bigText(text)).setShowWhen(true).setAutoCancel(true).build());
    }

    private void show(Engine.State s) {
        NotificationManager m = getSystemService(NotificationManager.class);
        Context words = Words.in(this);
        if (s == null) {
            m.notify(ONGOING, ongoing(this, words.getString(R.string.pass_failed)));
        } else if (s.last == 0) {
            m.notify(ONGOING, ongoing(this, words.getString(R.string.nothing_yet)));
        } else {
            m.notify(ONGOING, ongoing(this, words.getString(R.string.last_saved, time(this, s.last), s.coins)));
        }
        if (s == null || s.stalled) {
            warn(this);
        } else if (s.last > 0) {
            m.cancel(WARNING);
        }
        sendBroadcast(new Intent(EnginePlugin.REFRESH).setPackage(getPackageName()));
    }

    static String time(Context c, long seconds) {
        Date d = new Date(seconds * 1000);
        String t = DateFormat.getTimeFormat(c).format(d);
        return System.currentTimeMillis() - d.getTime() < 12 * 3_600_000L ? t : DateFormat.getMediumDateFormat(c).format(d) + " " + t;
    }

    private static Notification ongoing(Context c, String text) {
        return build(c, "recording", R.string.channel_recording, NotificationManager.IMPORTANCE_LOW,
                Words.in(c).getString(R.string.recording), text, "").setOngoing(true).build();
    }

    private static void warn(Context c) {
        String help = Words.in(c).getString(R.string.stalled_help);
        c.getSystemService(NotificationManager.class).notify(WARNING, build(c, "warnings", R.string.channel_warnings,
                NotificationManager.IMPORTANCE_HIGH, Words.in(c).getString(R.string.stalled), help, "")
                .setStyle(new Notification.BigTextStyle().bigText(help))
                .setOnlyAlertOnce(true).build());
    }

    private static Notification.Builder build(Context c, String channel, int name, int importance, String title, String text, String route) {
        c.getSystemService(NotificationManager.class)
                .createNotificationChannel(new NotificationChannel(channel, Words.in(c).getString(name), importance));
        PendingIntent open = PendingIntent.getActivity(c, route.hashCode(),
                new Intent(c, MainActivity.class).putExtra(MainActivity.ROUTE, route), PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(c, channel).setSmallIcon(R.drawable.ic_recording).setContentTitle(title)
                .setContentText(text).setContentIntent(open).setShowWhen(false);
    }

    @Override
    public void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
