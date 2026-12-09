package fr.salonrecettes.app;

import android.Manifest;
import android.app.Activity;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.CookieManager;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

public class MainActivity extends Activity {
    private static final String SALON_URL = "https://salon-recettes.onrender.com/";
    private static final int BACKGROUND = Color.rgb(10, 14, 28);
    private static final int REQUEST_CAMERA = 23;
    private static final String[] VIDEO_CAPTURE = {PermissionRequest.RESOURCE_VIDEO_CAPTURE};
    private WebView web;
    private PermissionRequest pendingCamera;
    private LinearLayout errorPanel;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(BACKGROUND);
        getWindow().setNavigationBarColor(BACKGROUND);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(BACKGROUND);
        web = new WebView(this);
        web.setBackgroundColor(BACKGROUND);
        web.getSettings().setJavaScriptEnabled(true);
        web.getSettings().setAllowFileAccess(false);
        web.getSettings().setAllowContentAccess(false);
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false);
        web.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) {
                runOnUiThread(() -> askForCamera(request));
            }

            @Override public void onPermissionRequestCanceled(PermissionRequest request) {
                if (pendingCamera == request) pendingCamera = null;
            }
        });
        web.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) {
                return !request.getUrl().toString().startsWith(SALON_URL);
            }

            @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) {
                if (request.isForMainFrame()) {
                    web.setVisibility(View.INVISIBLE);
                    errorPanel.setVisibility(View.VISIBLE);
                }
            }
        });
        root.addView(web, new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        errorPanel = buildErrorPanel();
        root.addView(errorPanel, new FrameLayout.LayoutParams(
            ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT));
        setContentView(root);
        openSalon();
    }

    private void askForCamera(PermissionRequest request) {
        Uri origin = request.getOrigin();
        String[] capabilities = request.getResources();
        if (!"https".equals(origin.getScheme())
                || !Uri.parse(SALON_URL).getHost().equals(origin.getHost())
                || (origin.getPort() != -1 && origin.getPort() != 443)
                || capabilities.length != 1
                || !PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(capabilities[0])
                || pendingCamera != null) {
            request.deny();
            return;
        }
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            request.grant(VIDEO_CAPTURE);
            return;
        }
        pendingCamera = request;
        requestPermissions(new String[]{Manifest.permission.CAMERA}, REQUEST_CAMERA);
    }

    @Override public void onRequestPermissionsResult(int code, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(code, permissions, results);
        if (code != REQUEST_CAMERA || pendingCamera == null) return;
        PermissionRequest request = pendingCamera;
        pendingCamera = null;
        if (results.length == 1 && results[0] == PackageManager.PERMISSION_GRANTED) {
            request.grant(VIDEO_CAPTURE);
        } else {
            request.deny();
        }
    }

    private LinearLayout buildErrorPanel() {
        LinearLayout panel = new LinearLayout(this);
        panel.setOrientation(LinearLayout.VERTICAL);
        panel.setGravity(Gravity.CENTER);
        int inset = (int) (24 * getResources().getDisplayMetrics().density);
        panel.setPadding(inset, inset, inset, inset);
        panel.setVisibility(View.GONE);
        TextView message = new TextView(this);
        message.setText("Connexion à Salon Recettes indisponible. Vérifiez votre accès à Internet.");
        message.setTextColor(Color.WHITE);
        message.setGravity(Gravity.CENTER);
        panel.addView(message);
        Button retry = new Button(this);
        retry.setText("Réessayer");
        retry.setOnClickListener(v -> openSalon());
        panel.addView(retry);
        return panel;
    }

    private void openSalon() {
        errorPanel.setVisibility(View.GONE);
        web.setVisibility(View.VISIBLE);
        web.loadUrl(SALON_URL);
    }

    @Override public void onDestroy() {
        if (pendingCamera != null) pendingCamera.deny();
        pendingCamera = null;
        if (web != null) web.destroy();
        super.onDestroy();
    }
}
