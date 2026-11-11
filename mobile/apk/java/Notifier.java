package com.tarek.agentstudio;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

/**
 * 11-Nov-2026 (Tarek: phone alerts). About every 15 minutes, with a network, Android runs this for a few seconds:
 * it reads the laptop's latest "notify" message through the encrypted relay (LinkPeek) and shows a notification when a
 * conversation needs Tarek or has finished. Nothing stays connected in between, so it costs almost no battery.
 * Android decides the exact moment; 15 minutes is the shortest it allows for this kind of job.
 */
public class Notifier extends JobService {
    static final int JOB = 4107;
    static final String CHANNEL = "alerts", PREFS = "notify";
    static final long MAX_AGE_MS = 6L * 3600 * 1000;

    static void schedule(Context c) {
        JobScheduler js = (JobScheduler) c.getSystemService(Context.JOB_SCHEDULER_SERVICE);
        if (js == null || js.getPendingJob(JOB) != null) return;
        js.schedule(new JobInfo.Builder(JOB, new ComponentName(c, Notifier.class))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setPeriodic(15 * 60 * 1000L).setPersisted(true).build());
    }

    static void channel(Context c) {
        NotificationManager nm = (NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE);
        NotificationChannel ch = new NotificationChannel(CHANNEL, "Agent Studio", NotificationManager.IMPORTANCE_HIGH);
        ch.setDescription("لما محادثة تحتاجك أو تخلص");
        nm.createNotificationChannel(ch);
    }

    /** The app saw this alert on screen already: do not notify for it later. */
    static void markSeen(Context c, long n) {
        SharedPreferences p = c.getSharedPreferences(PREFS, MODE_PRIVATE);
        if (n > p.getLong("last", 0)) p.edit().putLong("last", n).apply();
    }

    @Override
    public boolean onStartJob(final JobParameters params) {
        new Thread(() -> {
            try { check(getApplicationContext()); } catch (Throwable ex) { android.util.Log.w("ASNotify", "check failed: " + ex); }
            jobFinished(params, false);
        }, "as-notify").start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) { return false; }

    static void check(Context c) throws Exception {
        JSONObject link = link(c);
        String topic = link.getString("topic");
        byte[] key = Base64.getDecoder().decode(link.getString("key"));
        String json = null;
        for (String host : new String[] {"broker.emqx.io", "broker.hivemq.com"}) {
            try { json = LinkPeek.fetch(host, 8883, topic, "n", key, 8000); } catch (Exception ex) { android.util.Log.w("ASNotify", host + ": " + ex); }
            if (json != null) break;
        }
        SharedPreferences p = c.getSharedPreferences(PREFS, MODE_PRIVATE);
        long last = p.getLong("last", -1);
        android.util.Log.i("ASNotify", "checked: message=" + (json != null) + " last=" + last);
        if (json == null) {                                                   // nothing announced yet
            if (last < 0) p.edit().putLong("last", 0).apply();
            return;
        }
        JSONObject m = new JSONObject(json);
        long n = m.optLong("n", 0);
        if (last < 0) { p.edit().putLong("last", n).apply(); return; }       // first run: only remember where we are
        if (n <= last) return;
        p.edit().putLong("last", n).apply();
        JSONArray items = m.optJSONArray("items");
        if (items == null) return;
        channel(c);
        NotificationManager nm = (NotificationManager) c.getSystemService(Context.NOTIFICATION_SERVICE);
        long now = System.currentTimeMillis();
        int shown = 0;
        for (int i = 0; i < items.length() && shown < 4; i++) {
            JSONObject it = items.getJSONObject(i);
            long at = it.optLong("n", 0);
            if (at <= last || now - at > MAX_AGE_MS) continue;
            String kind = it.optString("kind");
            String head = "needs".equals(kind) ? "محتاجة قرارك" : "problem".equals(kind) ? "وقفت بمشكلة" : "خلصت";
            Intent open = new Intent(c, MainActivity.class).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP);
            PendingIntent pi = PendingIntent.getActivity(c, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            Notification note = new Notification.Builder(c, CHANNEL)
                    .setSmallIcon(android.R.drawable.stat_notify_chat)
                    .setContentTitle("Agent Studio: " + head)
                    .setContentText(it.optString("title"))
                    .setStyle(new Notification.BigTextStyle().bigText(it.optString("title")))
                    .setContentIntent(pi).setAutoCancel(true).setWhen(at).setShowWhen(true).build();
            nm.notify((it.optString("sid") + kind).hashCode(), note);
            android.util.Log.i("ASNotify", "shown: " + kind);
            shown++;
        }
    }

    /** The link secret the app was built with (assets/www/link.js: window.LINK={...};). */
    static JSONObject link(Context c) throws Exception {
        try (InputStream in = c.getAssets().open("www/link.js")) {
            ByteArrayOutputStream o = new ByteArrayOutputStream();
            byte[] buf = new byte[4096];
            for (int r; (r = in.read(buf)) > 0; ) o.write(buf, 0, r);
            String s = new String(o.toByteArray(), StandardCharsets.UTF_8);
            return new JSONObject(s.substring(s.indexOf('{'), s.lastIndexOf('}') + 1));
        }
    }
}
