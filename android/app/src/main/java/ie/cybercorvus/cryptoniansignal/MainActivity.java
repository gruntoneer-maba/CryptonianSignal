package ie.cybercorvus.cryptoniansignal;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.util.Log;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import java.io.File;
import java.io.IOException;
import java.io.OutputStream;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

public class MainActivity extends Activity {
    static final String REFRESH = "ie.cybercorvus.cryptoniansignal.REFRESH";
    private static final int SAVE_FILE = 1;
    private static final int DAYS_WANTED = 14;

    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final BroadcastReceiver refresher = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            refresh();
        }
    };

    @Override
    protected void onCreate(Bundle saved) {
        super.onCreate(saved);
        setContentView(R.layout.main);
        if (Build.VERSION.SDK_INT >= 30) {  // keep clear of the status bar, the navigation bar and the keyboard
            findViewById(R.id.scroll).setOnApplyWindowInsetsListener((v, in) -> {
                android.graphics.Insets s = in.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout() | WindowInsets.Type.ime());
                v.setPadding(s.left, s.top, s.right, s.bottom);
                return WindowInsets.CONSUMED;
            });
        }
        findViewById(R.id.toggle).setOnClickListener(v -> toggle());
        findViewById(R.id.allow_notifications).setOnClickListener(v -> askForNotifications());
        findViewById(R.id.allow_background).setOnClickListener(v -> askForBackground());
        findViewById(R.id.save_watchdog).setOnClickListener(v -> saveWatchdog());
        findViewById(R.id.open_healthchecks).setOnClickListener(v -> browse("https://healthchecks.io"));
        findViewById(R.id.export).setOnClickListener(v -> chooseFile());
        findViewById(R.id.about).setOnClickListener(v -> about());
        if (saved == null) {
            this.<EditText>findViewById(R.id.watchdog).setText(Settings.watchdog(this));
        }
    }

    @Override
    @SuppressLint("UnspecifiedRegisterReceiverFlag")
    protected void onResume() {
        super.onResume();
        IntentFilter f = new IntentFilter(REFRESH);
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(refresher, f, RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(refresher, f);
        }
        if (Settings.recording(this)) {
            RecorderService.start(this);  // brings the recorder back if the phone had killed it
        }
        refresh();
    }

    @Override
    protected void onPause() {
        unregisterReceiver(refresher);
        super.onPause();
    }

    @Override
    protected void onDestroy() {
        worker.shutdown();
        super.onDestroy();
    }

    private boolean notificationsAllowed() {
        return Build.VERSION.SDK_INT < 33
                || checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
    }

    private boolean backgroundAllowed() {
        return getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(getPackageName());
    }

    private void refresh() {
        boolean on = Settings.recording(this);
        this.<Button>findViewById(R.id.toggle).setText(on ? R.string.stop : R.string.start);
        show(R.id.need_notifications, !notificationsAllowed());
        show(R.id.need_background, !backgroundAllowed());
        this.<TextView>findViewById(R.id.status).setText(on ? R.string.recording : R.string.stopped);
        worker.execute(() -> {
            try {
                Engine.State s = Engine.state(this);
                runOnUiThread(() -> show(s));
            } catch (Exception | LinkageError e) {
                Log.e("Recorder", "no status", e);
            }
        });
    }

    private void show(Engine.State s) {
        boolean on = Settings.recording(this);
        this.<TextView>findViewById(R.id.status).setText(!on ? R.string.stopped : s.stalled ? R.string.stalled : R.string.recording);
        this.<TextView>findViewById(R.id.last).setText(s.last == 0 ? getString(R.string.nothing_yet)
                : getString(R.string.last_saved, RecorderService.time(this, s.last), s.coins));
        this.<TextView>findViewById(R.id.days).setText(getString(R.string.days, s.days, DAYS_WANTED));
    }

    private void show(int id, boolean visible) {
        findViewById(id).setVisibility(visible ? View.VISIBLE : View.GONE);
    }

    private void toggle() {
        if (!Settings.recording(this)) {
            Settings.setRecording(this, true);
            RecorderService.start(this);
            refresh();
            if (!notificationsAllowed()) {
                askForNotifications();
            }
            return;
        }
        new AlertDialog.Builder(this).setMessage(R.string.stop_question)
                .setNegativeButton(R.string.keep, null)
                .setPositiveButton(R.string.stop, (d, w) -> {
                    Settings.setRecording(this, false);
                    WakeReceiver.cancel(this);
                    RecorderService.stop(this);
                    refresh();
                }).show();
    }

    private void askForNotifications() {
        if (Build.VERSION.SDK_INT < 33) {
            return;
        }
        if (getPreferences(MODE_PRIVATE).getBoolean("asked", false)
                && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {
            startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, getPackageName()));
            return;
        }
        getPreferences(MODE_PRIVATE).edit().putBoolean("asked", true).apply();
        requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 0);
    }

    @SuppressLint("BatteryLife")  // recording around the clock is the whole purpose of this app
    private void askForBackground() {
        startActivity(new Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:" + getPackageName())));
    }

    private void saveWatchdog() {
        String url = this.<EditText>findViewById(R.id.watchdog).getText().toString().trim();
        worker.execute(() -> {
            boolean ok = url.isEmpty() || Engine.watchdogOk(this, url);
            runOnUiThread(() -> {
                if (ok) {
                    Settings.setWatchdog(this, url);
                    if (Settings.recording(this)) {
                        RecorderService.start(this);  // sends the first signal now
                    }
                }
                say(!ok ? R.string.watchdog_bad : url.isEmpty() ? R.string.watchdog_off : R.string.watchdog_saved);
            });
        });
    }

    private void chooseFile() {
        String day = new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(new Date());
        startActivityForResult(new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType("application/gzip").putExtra(Intent.EXTRA_TITLE, "recording-" + day + ".sqlite.gz"), SAVE_FILE);
    }

    @Override
    protected void onActivityResult(int request, int result, Intent data) {
        if (request != SAVE_FILE || result != RESULT_OK || data == null || data.getData() == null) {
            return;
        }
        Uri target = data.getData();
        say(R.string.saving);
        worker.execute(() -> {
            File copy = new File(getCacheDir(), "recording.sqlite.gz");
            int message = R.string.saved;
            try {
                Engine.save(this, copy.getPath());
                try (OutputStream out = getContentResolver().openOutputStream(target)) {
                    if (out == null) {
                        throw new IOException("no output");
                    }
                    Files.copy(copy.toPath(), out);
                }
            } catch (Exception e) {
                Log.e("Recorder", "export failed", e);
                message = R.string.save_failed;
            } finally {
                copy.delete();
            }
            int text = message;
            runOnUiThread(() -> say(text));
        });
    }

    private void about() {
        new AlertDialog.Builder(this).setTitle(R.string.app_name)
                .setMessage(getString(R.string.about_text, BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE))
                .setPositiveButton(R.string.source, (d, w) -> browse("https://github.com/gruntoneer-maba/CryptonianSignal"))
                .setNegativeButton(R.string.close, null).show();
    }

    private void browse(String url) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
        } catch (android.content.ActivityNotFoundException e) {
            Toast.makeText(this, url, Toast.LENGTH_LONG).show();
        }
    }

    private void say(int text) {
        Toast.makeText(this, text, Toast.LENGTH_LONG).show();
    }
}
