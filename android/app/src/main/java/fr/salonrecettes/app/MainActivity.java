package fr.salonrecettes.app;

import android.app.Activity;
import android.graphics.Color;
import android.os.Bundle;
import android.text.InputType;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.TextView;

import java.net.URI;

public class MainActivity extends Activity {
    private static final int BACKGROUND = Color.rgb(10, 14, 28);
    private WebView web;
    private String origin;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);
        origin = getPreferences(MODE_PRIVATE).getString("origin", "");
        if (origin.isEmpty()) setup(null);
        else open();
    }

    private String validOrigin(String input) {
        try {
            URI uri = URI.create(input.trim());
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null
                || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null
                || !(uri.getPath().isEmpty() || "/".equals(uri.getPath()))) return null;
            return "https://" + uri.getRawAuthority();
        } catch (IllegalArgumentException ex) {
            return null;
        }
    }

    private void setup(String notice) {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(BACKGROUND);
        int inset = (int) (24 * getResources().getDisplayMetrics().density);
        layout.setPadding(inset, inset, inset, inset);
        TextView title = new TextView(this);
        title.setText("Salon Recettes");
        title.setTextColor(Color.WHITE);
        title.setTextSize(32);
        layout.addView(title);
        TextView instructions = new TextView(this);
        instructions.setText(notice == null ? "Saisissez l’adresse HTTPS du salon." : notice);
        instructions.setTextColor(Color.WHITE);
        layout.addView(instructions);
        EditText url = new EditText(this);
        url.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        url.setHint("https://salon.example.com");
        url.setText(origin);
        layout.addView(url);
        Button connect = new Button(this);
        connect.setText("Ouvrir mon salon");
        connect.setOnClickListener(v -> {
            String address = validOrigin(url.getText().toString());
            if (address == null) {
                url.setError("Saisissez une adresse HTTPS sans chemin.");
                return;
            }
            if (!address.equals(origin)) CookieManager.getInstance().removeAllCookies(null);
            origin = address;
            getPreferences(MODE_PRIVATE).edit().putString("origin", origin).apply();
            open();
        });
        layout.addView(connect);
        setContentView(layout);
    }

    private void open() {
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        layout.setBackgroundColor(BACKGROUND);
        Button settings = new Button(this);
        settings.setText("Adresse du salon");
        settings.setOnClickListener(v -> {
            web.destroy();
            web = null;
            setup(null);
        });
        layout.addView(settings);

        web = new WebView(this);
        web.setBackgroundColor(BACKGROUND);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(origin + "/");
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    view.post(() -> {
                        if (web != view) return;
                        view.destroy();
                        web = null;
                        setup("Connexion au salon impossible. Vérifiez le réseau et l’adresse HTTPS.");
                    });
                }
            }
        });
        layout.addView(web, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, 0, 1));
        setContentView(layout);
        web.loadUrl(origin + "/");
    }

    @Override public void onDestroy() {
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
