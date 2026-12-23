package app.vercel.healaura;

import androidx.browser.customtabs.CustomTabsCallback;

import com.google.androidbrowserhelper.trusted.LauncherActivity;

/** Opens the HealAura website full screen, through the phone's browser. */
public class MainActivity extends LauncherActivity {
    /**
     * The library's own callback closes the app when a page fails to load. Someone
     * reaching for help on a bad connection should see the page's message instead.
     */
    @Override
    protected CustomTabsCallback getCustomTabsCallback() {
        return new CustomTabsCallback();
    }
}
