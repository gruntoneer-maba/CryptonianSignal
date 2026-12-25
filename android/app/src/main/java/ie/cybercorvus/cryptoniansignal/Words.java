package ie.cybercorvus.cryptoniansignal;

import android.content.Context;
import android.content.res.Configuration;

import java.util.Locale;

/** Notifications speak the language chosen in the app, not only the phone's. */
final class Words {
    private Words() {}

    static String phone(Context c) {
        return c.getResources().getConfiguration().getLocales().get(0).getLanguage();
    }

    static String language(Context c) {
        String chosen = Settings.language(c);
        return chosen.isEmpty() ? phone(c) : chosen;
    }

    static Context in(Context c) {
        Configuration f = new Configuration(c.getResources().getConfiguration());
        f.setLocale(Locale.forLanguageTag(language(c)));
        return c.createConfigurationContext(f);
    }
}
