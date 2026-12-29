package ie.cybercorvus.cryptoniansignal;

import android.Manifest;
import android.annotation.SuppressLint;
import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.os.Build;
import android.os.PowerManager;
import android.provider.DocumentsContract;
import android.util.Base64;
import android.util.Log;

import androidx.activity.result.ActivityResult;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.ActivityCallback;
import com.getcapacitor.annotation.CapacitorPlugin;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** What the screens may ask of the phone. The other side of this list is app/src/engine.ts. */
@CapacitorPlugin(name = "Engine")
public class EnginePlugin extends Plugin {
    static final String REFRESH = "ie.cybercorvus.cryptoniansignal.REFRESH";
    private static final String TAG = "Engine";
    private static final int LARGEST_FILE = 20 << 20;

    private final ExecutorService workers = Executors.newFixedThreadPool(3);
    private final BroadcastReceiver refresher = new BroadcastReceiver() {
        @Override
        public void onReceive(Context c, Intent i) {
            notifyListeners("changed", new JSObject());
        }
    };

    private interface Work {
        JSObject run() throws Exception;
    }

    /** Python is slow, so nothing here may run on the main thread. */
    private void work(PluginCall call, Work w) {
        workers.execute(() -> {
            try {
                call.resolve(w.run());
            } catch (Exception | LinkageError e) {
                Log.e(TAG, call.getMethodName() + " failed", e);
                call.reject("ENGINE_FAILED");
            }
        });
    }

    private static JSObject answer(String key, Object value) {
        JSObject o = new JSObject();
        o.put(key, value);
        return o;
    }

    @Override
    @SuppressLint("UnspecifiedRegisterReceiverFlag")
    protected void handleOnResume() {
        IntentFilter f = new IntentFilter(REFRESH);
        if (Build.VERSION.SDK_INT >= 33) {
            getContext().registerReceiver(refresher, f, Context.RECEIVER_NOT_EXPORTED);
        } else {
            getContext().registerReceiver(refresher, f);
        }
        if (Settings.recording(getContext())) {
            RecorderService.start(getContext());  // brings the recorder back if the phone had killed it
        }
        Context app = getContext().getApplicationContext();
        workers.execute(() -> Backup.ifDue(app, false));
        notifyListeners("changed", new JSObject());  // a permission may have been given meanwhile
    }

    @Override
    protected void handleOnPause() {
        getContext().unregisterReceiver(refresher);
    }

    @Override
    protected void handleOnDestroy() {
        workers.shutdown();
    }

    @PluginMethod
    public void call(PluginCall call) {
        String view = call.getString("view", ""), args = call.getString("args", "{}");
        work(call, () -> answer("json", Engine.view(getContext(), view, args)));
    }

    @PluginMethod
    public void device(PluginCall call) {
        Context c = getContext();
        work(call, () -> {
            Engine.State s = Engine.state(c);
            JSObject o = new JSObject();
            o.put("recording", Settings.recording(c));
            o.put("last", s.last);
            o.put("coins", s.coins);
            o.put("days", s.days);
            o.put("stalled", s.stalled && Settings.recording(c));
            o.put("notifications", notificationsAllowed());
            o.put("background", c.getSystemService(PowerManager.class).isIgnoringBatteryOptimizations(c.getPackageName()));
            o.put("watchdog", Settings.watchdog(c));
            o.put("mailTo", Settings.mailTo(c));
            o.put("mailKey", !Settings.mailKey(c).isEmpty());
            o.put("coinbaseKey", Settings.coinbaseKey(c) != null);
            o.put("weekly", Backup.state(c));
            o.put("version", BuildConfig.VERSION_NAME);
            o.put("build", BuildConfig.VERSION_CODE);
            o.put("language", Words.phone(c));
            return o;
        });
    }

    @PluginMethod
    public void opened(PluginCall call) {
        call.resolve(answer("route", MainActivity.wanted()));
    }

    /** After the owner changed what the watch depends on, so that they need not wait for the next alarm. */
    @PluginMethod
    public void watch(PluginCall call) {
        if (Settings.recording(getContext())) {
            FastWatch.ensure(getContext());
        }
        call.resolve();
    }

    @PluginMethod
    public void setLanguage(PluginCall call) {
        Settings.setLanguage(getContext(), "ro".equals(call.getString("language")) ? "ro" : "en");
        call.resolve();
    }

    @PluginMethod
    public void setRecording(PluginCall call) {
        boolean on = Boolean.TRUE.equals(call.getBoolean("on"));
        Settings.setRecording(getContext(), on);
        if (on) {
            RecorderService.start(getContext());
        } else {
            WakeReceiver.cancel(getContext());
            RecorderService.stop(getContext());
        }
        call.resolve();
    }

    private boolean notificationsAllowed() {
        return Build.VERSION.SDK_INT < 33 || getContext().checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED;
    }

    @PluginMethod
    public void askNotifications(PluginCall call) {
        Activity a = getActivity();
        if (Build.VERSION.SDK_INT >= 33) {
            boolean asked = a.getPreferences(Context.MODE_PRIVATE).getBoolean("asked", false);
            if (asked && !a.shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)) {  // Android no longer shows its question
                a.startActivity(new Intent(android.provider.Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                        .putExtra(android.provider.Settings.EXTRA_APP_PACKAGE, a.getPackageName()));
            } else {
                a.getPreferences(Context.MODE_PRIVATE).edit().putBoolean("asked", true).apply();
                a.requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 0);
            }
        }
        call.resolve();
    }

    @PluginMethod
    @SuppressLint("BatteryLife")  // recording around the clock is the whole purpose of this app
    public void askBackground(PluginCall call) {
        getActivity().startActivity(new Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:" + getContext().getPackageName())));
        call.resolve();
    }

    @PluginMethod
    public void setWatchdog(PluginCall call) {
        String url = call.getString("url", "");
        work(call, () -> {
            boolean ok = url.isEmpty() || Engine.watchdogOk(getContext(), url);
            if (ok) {
                Settings.setWatchdog(getContext(), url);
                if (Settings.recording(getContext())) {
                    RecorderService.start(getContext());  // sends the first sign of life now
                }
            }
            return answer("ok", ok);
        });
    }

    @PluginMethod
    public void setMail(PluginCall call) {
        String to = call.getString("to", ""), key = call.getString("key");
        work(call, () -> {
            Settings.setMail(getContext(), to, key);
            return new JSObject();
        });
    }

    @PluginMethod
    public void testMail(PluginCall call) {
        work(call, () -> answer("code", Engine.testMail(getContext())));
    }

    @PluginMethod
    public void connectAccount(PluginCall call) {
        String text = call.getString("text", "");
        work(call, () -> answer("code", Engine.connectAccount(getContext(), text)));
    }

    @PluginMethod
    public void refreshAccount(PluginCall call) {
        work(call, () -> answer("code", Engine.refreshAccount(getContext())));
    }

    @PluginMethod
    public void checkCoin(PluginCall call) {
        String coin = call.getString("coin", "");
        work(call, () -> answer("code", Engine.checkCoin(getContext(), coin)));
    }

    @PluginMethod
    public void readVolumes(PluginCall call) {
        work(call, () -> answer("code", Engine.readVolumes(getContext())));
    }

    @PluginMethod
    public void disconnectAccount(PluginCall call) {
        work(call, () -> {
            Engine.disconnectAccount(getContext());
            return new JSObject();
        });
    }

    @PluginMethod
    public void testAlert(PluginCall call) {
        Context words = Words.in(getContext());
        RecorderService.alert(getContext(), "test", words.getString(R.string.test_title), words.getString(R.string.test_text), false, "");
        call.resolve();
    }

    @PluginMethod
    public void browse(PluginCall call) {
        String url = call.getString("url", "");
        if (url.startsWith("https://")) {
            try {
                getActivity().startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(url)));
            } catch (ActivityNotFoundException e) {
                call.reject("NO_BROWSER");
                return;
            }
        }
        call.resolve();
    }

    // Files. The owner picks the place, so the app needs no storage permission. ---------------------------
    private void create(PluginCall call, String name, String type, String next) {
        startActivityForResult(call, new Intent(Intent.ACTION_CREATE_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE)
                .setType(type).putExtra(Intent.EXTRA_TITLE, name), next);
    }

    private static Uri chosen(ActivityResult r) {
        return r.getResultCode() == Activity.RESULT_OK && r.getData() != null ? r.getData().getData() : null;
    }

    private OutputStream output(Uri to) throws IOException {
        OutputStream out = getContext().getContentResolver().openOutputStream(to, "wt");
        if (out == null) {
            throw new IOException("no output");
        }
        return out;
    }

    @PluginMethod
    public void saveRecording(PluginCall call) {
        create(call, "recording-" + new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(new Date()) + ".sqlite.gz", "application/gzip", "recordingPlace");
    }

    @ActivityCallback
    private void recordingPlace(PluginCall call, ActivityResult r) {
        Uri to = chosen(r);
        if (call == null) {
            return;
        }
        work(call, () -> {
            if (to != null) {
                File copy = new File(getContext().getCacheDir(), "recording.sqlite.gz");
                try (OutputStream out = output(to)) {
                    Engine.save(getContext(), copy.getPath());
                    Files.copy(copy.toPath(), out);
                } finally {
                    copy.delete();
                }
            }
            return answer("saved", to != null);
        });
    }

    @PluginMethod
    public void saveFile(PluginCall call) {
        create(call, call.getString("name", "backup"), "application/octet-stream", "filePlace");
    }

    @ActivityCallback
    private void filePlace(PluginCall call, ActivityResult r) {
        Uri to = chosen(r);
        if (call == null) {
            return;
        }
        work(call, () -> {
            if (to != null) {
                try (OutputStream out = output(to)) {
                    out.write(Base64.decode(call.getString("data", ""), Base64.DEFAULT));
                }
            }
            return answer("saved", to != null);
        });
    }

    @PluginMethod
    public void weeklyOn(PluginCall call) {
        startActivityForResult(call, new Intent(Intent.ACTION_OPEN_DOCUMENT_TREE)
                .putExtra(DocumentsContract.EXTRA_INITIAL_URI, DocumentsContract.buildDocumentUri("com.android.externalstorage.documents", "primary:Documents")), "folderChosen");
    }

    @ActivityCallback
    private void folderChosen(PluginCall call, ActivityResult r) {
        Uri folder = chosen(r);
        if (call == null) {
            return;
        }
        work(call, () -> {
            if (folder == null) {
                return answer("chosen", false);
            }
            JSObject o = answer("chosen", true);
            o.put("code", Backup.turnOn(getContext(), folder, call.getString("key", ""), call.getString("salt", ""), call.getInt("rounds", 0)));
            return o;
        });
    }

    @PluginMethod
    public void weeklyNow(PluginCall call) {
        work(call, () -> answer("code", Backup.now(getContext())));
    }

    @PluginMethod
    public void weeklyOff(PluginCall call) {
        work(call, () -> {
            Backup.turnOff(getContext());
            return new JSObject();
        });
    }

    @PluginMethod
    public void openFile(PluginCall call) {
        startActivityForResult(call, new Intent(Intent.ACTION_OPEN_DOCUMENT).addCategory(Intent.CATEGORY_OPENABLE).setType("*/*"), "fileChosen");
    }

    @ActivityCallback
    private void fileChosen(PluginCall call, ActivityResult r) {
        Uri from = chosen(r);
        if (call == null) {
            return;
        }
        work(call, () -> {
            if (from == null) {
                return new JSObject();
            }
            try (InputStream in = getContext().getContentResolver().openInputStream(from)) {
                if (in == null) {
                    throw new IOException("no input");
                }
                java.io.ByteArrayOutputStream all = new java.io.ByteArrayOutputStream();
                byte[] part = new byte[1 << 16];
                for (int n; (n = in.read(part)) > 0 && all.size() <= LARGEST_FILE; ) {
                    all.write(part, 0, n);
                }
                return answer("data", all.size() > LARGEST_FILE ? "" : Base64.encodeToString(all.toByteArray(), Base64.NO_WRAP));
            }
        });
    }
}
