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
import android.text.format.DateFormat;
import android.util.Log;

import java.util.Date;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;

/** Keeps the app alive and saves one round of quotes each time it is woken. */
public class RecorderService extends Service {
    private static final String TAG = "Recorder";
    private static final int ONGOING = 1, WARNING = 2;
    private static final long LONGEST_PASS = 5 * 60_000L;
    private static PowerManager.WakeLock awake;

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
        Notification n = ongoing(this, getString(R.string.starting));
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
            }
            release(this);
        });
    }

    private void show(Engine.State s) {
        NotificationManager m = getSystemService(NotificationManager.class);
        if (s == null) {
            m.notify(ONGOING, ongoing(this, getString(R.string.pass_failed)));
        } else if (s.last == 0) {
            m.notify(ONGOING, ongoing(this, getString(R.string.nothing_yet)));
        } else {
            m.notify(ONGOING, ongoing(this, getString(R.string.last_saved, time(this, s.last), s.coins)));
        }
        if (s == null || s.stalled) {
            warn(this);
        } else if (s.last > 0) {
            m.cancel(WARNING);
        }
        sendBroadcast(new Intent(MainActivity.REFRESH).setPackage(getPackageName()));
    }

    static String time(Context c, long seconds) {
        Date d = new Date(seconds * 1000);
        String t = DateFormat.getTimeFormat(c).format(d);
        return System.currentTimeMillis() - d.getTime() < 12 * 3_600_000L ? t : DateFormat.getMediumDateFormat(c).format(d) + " " + t;
    }

    private static Notification ongoing(Context c, String text) {
        return build(c, "recording", R.string.channel_recording, NotificationManager.IMPORTANCE_LOW,
                c.getString(R.string.recording), text).setOngoing(true).build();
    }

    private static void warn(Context c) {
        c.getSystemService(NotificationManager.class).notify(WARNING, build(c, "warnings", R.string.channel_warnings,
                NotificationManager.IMPORTANCE_HIGH, c.getString(R.string.stalled), c.getString(R.string.stalled_help))
                .setStyle(new Notification.BigTextStyle().bigText(c.getString(R.string.stalled_help)))
                .setOnlyAlertOnce(true).build());
    }

    private static Notification.Builder build(Context c, String channel, int name, int importance, String title, String text) {
        c.getSystemService(NotificationManager.class)
                .createNotificationChannel(new NotificationChannel(channel, c.getString(name), importance));
        PendingIntent open = PendingIntent.getActivity(c, 0, new Intent(c, MainActivity.class), PendingIntent.FLAG_IMMUTABLE);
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
