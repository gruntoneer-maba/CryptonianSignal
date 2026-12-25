package ie.cybercorvus.cryptoniansignal;

import android.app.AlarmManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.os.Build;

/** Wakes the recorder every ten minutes, after a restart, and after an update of the app. */
public class WakeReceiver extends BroadcastReceiver {
    private static final long EVERY = 10 * 60_000L;
    private static final long OFFSET = 60_000L;  // a minute past, so the hour's new funding rate is out

    @Override
    public void onReceive(Context c, Intent intent) {
        String action = intent.getAction();  // our own alarm has none
        if (action != null && !action.equals(Intent.ACTION_BOOT_COMPLETED) && !action.equals(Intent.ACTION_MY_PACKAGE_REPLACED)) {
            return;
        }
        if (Settings.recording(c)) {
            schedule(c);  // first, so that no failure below can end the chain of alarms
            RecorderService.start(c);
        }
    }

    static void schedule(Context c) {
        AlarmManager alarms = c.getSystemService(AlarmManager.class);
        long at = next(System.currentTimeMillis());
        if (Build.VERSION.SDK_INT < 31 || alarms.canScheduleExactAlarms()) {
            alarms.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pending(c));
        } else {
            alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pending(c));
        }
    }

    static long next(long now) {
        return Math.floorDiv(now - OFFSET, EVERY) * EVERY + EVERY + OFFSET;
    }

    static void cancel(Context c) {
        c.getSystemService(AlarmManager.class).cancel(pending(c));
    }

    private static PendingIntent pending(Context c) {
        return PendingIntent.getBroadcast(c, 0, new Intent(c, WakeReceiver.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
    }
}
