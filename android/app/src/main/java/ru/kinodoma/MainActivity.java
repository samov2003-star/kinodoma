package ru.kinodoma;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.ActivityInfo;
import android.graphics.Color;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.View;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.view.WindowManager;
import android.webkit.JavascriptInterface;
import android.webkit.WebResourceRequest;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;

import com.chaquo.python.Python;

import java.io.File;

/** A full-screen WebView over the video server that runs inside the app (Python, see android_main.py). */
public class MainActivity extends Activity {
    static final int PORT = 8765;
    volatile boolean visible;
    static final String HOME = "http://127.0.0.1:" + PORT + "/";
    WebView web;
    boolean landscape = false, full = false;

    static final String LOADING = "<!DOCTYPE html><html><head><meta name='viewport' content='width=device-width,initial-scale=1'>"
        + "<style>body{margin:0;height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;"
        + "background:#07060c;color:#a59bcb;font:18px system-ui,sans-serif;text-align:center;padding:0 30px}"
        + "b{font:700 30px monospace;letter-spacing:.2em;background:linear-gradient(135deg,#ff3dce,#8b5cff 55%,#4062ff);"
        + "-webkit-background-clip:text;color:transparent;margin-bottom:26px}"
        + "i{width:42px;height:42px;border:4px solid rgba(160,130,255,.3);border-top-color:#ff3dce;border-radius:50%;"
        + "animation:s .8s linear infinite;margin-bottom:22px}@keyframes s{to{transform:rotate(360deg)}}"
        + "button{margin-top:26px;font:700 18px system-ui;color:#fff;background:linear-gradient(135deg,#ff3dce,#8b5cff);"
        + "border:0;border-radius:14px;padding:16px 26px}</style></head>"
        + "<body><b>КИНО ДОМА</b><i id=s></i><div id=m>Запускаю…</div><script>var n=0,m=document.getElementById('m');"
        + "function stop(t){document.getElementById('s').style.display='none';m.innerHTML=t+"
        + "'<br><button onclick=\\'Android.restart()\\'>Перезапустить</button>'}"
        + "function p(){n++;var e=window.Android&&Android.startError();"
        + "if(e)return stop('Не запустилось: '+e.replace(/</g,'&lt;'));"
        + "if(n==8)m.textContent='Первый запуск — подготовка, это до минуты';"
        + "if(n==90)return stop('Запуск идёт слишком долго.');"
        + "fetch('/api/settings',{cache:'no-store'}).then(function(r){if(r.ok)location.replace('/');else setTimeout(p,700)})"
        + ".catch(function(){setTimeout(p,700)})}p()</script></body></html>";

    @Override
    protected void onCreate(Bundle b) {
        super.onCreate(b);
        web = new WebView(this);
        web.setBackgroundColor(Color.parseColor("#07060c"));
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setMediaPlaybackRequiresUserGesture(false);
        s.setBuiltInZoomControls(true);                     // pinch to zoom (manga, small text)
        s.setDisplayZoomControls(false);
        s.setUseWideViewPort(true);
        web.addJavascriptInterface(new Bridge(), "Android");
        web.setWebViewClient(new WebViewClient() {
            @Override
            public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) {
                String u = r.getUrl().toString();
                if (u.startsWith(HOME)) return false;
                openExternal(u);
                return true;
            }
        });
        setContentView(web);

        File out = getExternalFilesDir(null);
        if (BuildConfig.DOWNLOADS) {                // downloads go to the phone's "Download/Кино дома" folder
            if (Build.VERSION.SDK_INT < 29
                && checkSelfPermission(android.Manifest.permission.WRITE_EXTERNAL_STORAGE) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                requestPermissions(new String[]{android.Manifest.permission.WRITE_EXTERNAL_STORAGE}, 1);
            File pub = new File(android.os.Environment.getExternalStoragePublicDirectory(android.os.Environment.DIRECTORY_DOWNLOADS), "Кино дома");
            if (pub.isDirectory() || pub.mkdirs()) out = pub;
        }
        if (BuildConfig.DOWNLOADS) new Thread(() -> {      // a download is running: keep the phone awake for it
            while (true) {
                try { Thread.sleep(4000); } catch (InterruptedException e) { return; }
                if (DlService.running || !visible) continue;
                Object[] r = DlService.jobs();
                if (r != null && (int) r[0] > 0) runOnUiThread(() -> { try { DlService.start(this); } catch (Exception ignored) {} });
            }
        }).start();
        final String data = getFilesDir().getAbsolutePath();
        final String outDir = (out != null ? out : getFilesDir()).getAbsolutePath();
        new Thread(() -> {
            try {
                Python.getInstance().getModule("android_main").callAttr("start", data, outDir, PORT, BuildConfig.DOWNLOADS);
            } catch (Throwable e) {
                runOnUiThread(() -> web.loadDataWithBaseURL(HOME,
                    "<body style='background:#07060c;color:#ff4d6d;font:18px sans-serif;padding:30px'>Не запустилось: "
                        + android.text.Html.escapeHtml(String.valueOf(e)) + "</body>", "text/html", "utf-8", null));
            }
        }).start();
        String was = null;
        if (b != null && web.restoreState(b) != null) was = web.getUrl();
        if (was == null || !was.startsWith(HOME))            // fresh start, or the loading page (it cannot be restored)
            web.loadDataWithBaseURL(HOME, LOADING, "text/html", "utf-8", null);
    }

    @Override
    protected void onSaveInstanceState(Bundle b) {
        super.onSaveInstanceState(b);
        web.saveState(b);
    }

    void openExternal(String u) {
        try {
            startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse(u)));
        } catch (Exception ignored) {
        }
    }

    @Override
    @SuppressWarnings("deprecation")
    public void onBackPressed() {
        web.evaluateJavascript("window.appBack?appBack():false", v -> {
            if (!"true".equals(v)) moveTaskToBack(true);      // keep the app (and the server) alive
        });
    }

    @Override
    protected void onResume() {
        super.onResume();
        visible = true;
    }

    @Override
    protected void onPause() {
        visible = false;
        web.evaluateJavascript("window.appPause&&appPause()", null);
        super.onPause();
    }

    @Override
    public void onWindowFocusChanged(boolean has) {
        super.onWindowFocusChanged(has);
        if (has) applyFull();
    }

    @SuppressWarnings("deprecation")
    void applyFull() {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController c = getWindow().getInsetsController();
            if (c == null) return;
            if (full) {
                c.hide(WindowInsets.Type.systemBars());
                c.setSystemBarsBehavior(WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE);
            } else c.show(WindowInsets.Type.systemBars());
        } else {
            getWindow().getDecorView().setSystemUiVisibility(full
                ? View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY | View.SYSTEM_UI_FLAG_FULLSCREEN | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                  | View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN | View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                : 0);
        }
    }

    void applyOrientation() {
        setRequestedOrientation(landscape ? ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
            : ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED);
    }

    /** Called from the page as window.Android.* */
    class Bridge {
        @JavascriptInterface
        public void setFullscreen(boolean on) {
            runOnUiThread(() -> { full = on; applyFull(); });
        }

        @JavascriptInterface
        public void landscape(boolean on) {
            runOnUiThread(() -> { landscape = on; applyOrientation(); });
        }

        @JavascriptInterface
        public void toggleOrientation() {
            runOnUiThread(() -> { landscape = !landscape; applyOrientation(); });
        }

        @JavascriptInterface
        public void keepAwake(boolean on) {
            runOnUiThread(() -> {
                if (on) getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                else getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
            });
        }

        @JavascriptInterface
        public void downloading() {
            if (!BuildConfig.DOWNLOADS) return;
            runOnUiThread(() -> {
                if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) != android.content.pm.PackageManager.PERMISSION_GRANTED)
                    requestPermissions(new String[]{android.Manifest.permission.POST_NOTIFICATIONS}, 2);
                try { DlService.start(MainActivity.this); } catch (Exception ignored) {}
            });
        }

        @JavascriptInterface
        public void openUrl(String u) {
            runOnUiThread(() -> openExternal(u));
        }

        /** The copied link, only when the person presses "Вставить". */
        @JavascriptInterface
        public String clip() {
            try {
                android.content.ClipData c = ((android.content.ClipboardManager) getSystemService(CLIPBOARD_SERVICE)).getPrimaryClip();
                return c == null || c.getItemCount() == 0 ? "" : String.valueOf(c.getItemAt(0).coerceToText(MainActivity.this));
            } catch (Exception e) {
                return "";
            }
        }

        @JavascriptInterface
        public String startError() {
            try {
                return Python.getInstance().getModule("android_main").get("error").toString();
            } catch (Throwable e) {
                return "";
            }
        }

        @JavascriptInterface
        public void restart() {
            runOnUiThread(() -> {
                Intent i = getPackageManager().getLaunchIntentForPackage(getPackageName());
                startActivity(Intent.makeRestartActivityTask(i.getComponent()));
                Runtime.getRuntime().exit(0);
            });
        }
    }
}
