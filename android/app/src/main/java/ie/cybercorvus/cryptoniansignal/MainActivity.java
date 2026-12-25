package ie.cybercorvus.cryptoniansignal;

import android.os.Bundle;

import androidx.activity.OnBackPressedCallback;

import com.getcapacitor.BridgeActivity;

/** Shows the screens built in app/. Everything the phone itself has to do is in EnginePlugin. */
public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle saved) {
        registerPlugin(EnginePlugin.class);
        super.onCreate(saved);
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
}
