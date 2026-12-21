package ru.kinodoma;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Context;
import android.content.Intent;
import android.content.pm.ServiceInfo;
import android.net.wifi.WifiManager;
import android.os.Build;
import android.os.IBinder;
import android.os.PowerManager;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;

/** Keeps the phone awake and online while the local server downloads; stops itself when the queue is empty. */
public class DlService extends Service {
    static final String CH = "dl";
    static volatile boolean running;
    PowerManager.WakeLock wake;
    WifiManager.WifiLock wifi;
    volatile boolean stop;

    static void start(Context c) {
        if (running) return;
        Intent i = new Intent(c, DlService.class);
        if (Build.VERSION.SDK_INT >= 26) c.startForegroundService(i); else c.startService(i);
    }

    Notification note(String text) {
        Notification.Builder b = Build.VERSION.SDK_INT >= 26 ? new Notification.Builder(this, CH) : new Notification.Builder(this);
        Intent open = getPackageManager().getLaunchIntentForPackage(getPackageName());
        b.setSmallIcon(android.R.drawable.stat_sys_download).setContentTitle("Кино дома: скачиваю")
            .setContentText(text).setOngoing(true).setOnlyAlertOnce(true)
            .setContentIntent(PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE));
        return b.build();
    }

    @Override public int onStartCommand(Intent intent, int flags, int id) {
        if (running) return START_NOT_STICKY;
        running = true;
        if (Build.VERSION.SDK_INT >= 26) {
            NotificationChannel ch = new NotificationChannel(CH, "Скачивание", NotificationManager.IMPORTANCE_LOW);
            getSystemService(NotificationManager.class).createNotificationChannel(ch);
        }
        try {
            if (Build.VERSION.SDK_INT >= 29) startForeground(1, note("Идёт скачивание"), ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC);
            else startForeground(1, note("Идёт скачивание"));
        } catch (Exception e) { running = false; stopSelf(); return START_NOT_STICKY; }
        wake = ((PowerManager) getSystemService(POWER_SERVICE)).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "kinodoma:dl");
        wake.acquire(6 * 3600 * 1000L);
        try {
            WifiManager wm = (WifiManager) getApplicationContext().getSystemService(WIFI_SERVICE);
            wifi = wm.createWifiLock(Build.VERSION.SDK_INT >= 29 ? WifiManager.WIFI_MODE_FULL_LOW_LATENCY : WifiManager.WIFI_MODE_FULL_HIGH_PERF, "kinodoma:dl");
            wifi.acquire();
        } catch (Exception ignored) {}
        new Thread(this::watch).start();
        return START_NOT_STICKY;
    }

    void watch() {
        int idle = 0;
        NotificationManager nm = (NotificationManager) getSystemService(NOTIFICATION_SERVICE);
        while (!stop && idle < 3) {
            try { Thread.sleep(5000); } catch (InterruptedException e) { break; }
            Object[] r = jobs();
            int active = r == null ? 1 : (int) r[0];      // server busy: keep going
            double sum = r == null ? 0 : (double) r[1]; String title = r == null ? "" : (String) r[2];
            if (active == 0) { idle++; continue; }
            idle = 0;
            String t = (active > 1 ? active + " видео · " : title + " · ") + Math.round(sum / active) + "%";
            try { nm.notify(1, note(t)); } catch (Exception ignored) {}
        }
        stopSelf();
    }

    /** {active count, progress sum, first title} of the local server's queue, or null if it did not answer. */
    static Object[] jobs() {
        try {
            HttpURLConnection c = (HttpURLConnection) new URL(MainActivity.HOME + "api/jobs").openConnection();
            c.setConnectTimeout(3000); c.setReadTimeout(5000);
            InputStream in = c.getInputStream(); ByteArrayOutputStream o = new ByteArrayOutputStream();
            byte[] buf = new byte[8192]; int n; while ((n = in.read(buf)) > 0) o.write(buf, 0, n); in.close();
            JSONArray a = new JSONArray(o.toString("UTF-8"));
            int active = 0; double sum = 0; String title = "";
            for (int i = 0; i < a.length(); i++) {
                JSONObject j = a.getJSONObject(i); String st = j.optString("status");
                if (st.equals("queued") || st.equals("running")) {
                    active++; sum += j.optDouble("progress", 0);
                    if (title.isEmpty()) title = j.optString("title");
                }
            }
            return new Object[]{active, sum, title};
        } catch (Exception e) { return null; }
    }

    @Override public void onDestroy() {
        stop = true; running = false;
        try { if (wake != null && wake.isHeld()) wake.release(); } catch (Exception ignored) {}
        try { if (wifi != null && wifi.isHeld()) wifi.release(); } catch (Exception ignored) {}
        super.onDestroy();
    }

    @Override public IBinder onBind(Intent i) { return null; }
}
