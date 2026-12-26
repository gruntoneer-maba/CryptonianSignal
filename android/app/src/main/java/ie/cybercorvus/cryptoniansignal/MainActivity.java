package ie.cybercorvus.cryptoniansignal;

import android.content.Intent;
import android.os.Bundle;

import androidx.activity.OnBackPressedCallback;

import com.getcapacitor.BridgeActivity;

import java.util.concurrent.atomic.AtomicReference;

/** Shows the screens built in app/. Everything the phone itself has to do is in EnginePlugin. */
public class MainActivity extends BridgeActivity {
    static final String ROUTE = "route";
    private static final AtomicReference<String> wanted = new AtomicReference<>("");

    @Override
    public void onCreate(Bundle saved) {
        registerPlugin(EnginePlugin.class);
        super.onCreate(saved);
        if (saved == null) {
            remember(getIntent());
        }
        getOnBackPressedDispatcher().addCallback(this, new OnBackPressedCallback(true) {
            @Override
            public void handleOnBackPressed() {
                if (bridge != null && bridge.getWebView().canGoBack()) {
                    bridge.getWebView().goBack();
                } else {
                    moveTaskToBack(true);
                }
            }
        });
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        remember(intent);
    }

    private static void remember(Intent i) {
        String route = i == null || (i.getFlags() & Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY) != 0 ? null : i.getStringExtra(ROUTE);
        wanted.set(route == null ? "" : route);
    }

    /** The screen that a tapped notification asks for, once. */
    static String wanted() {
        return wanted.getAndSet("");
    }
}
