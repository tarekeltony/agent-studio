"""Build Tarek's Agent Studio phone app (Android APK, no Gradle), 10-Nov-2026.

Same pipeline as his family medical guide app: aapt2 + javac + d8 + zipalign + apksigner from the Android SDK
(build-tools 35, platform android-35 under %LOCALAPPDATA%\\Android\\Sdk) and a JDK.

  python mobile/apk/build_apk.py            -> %LOCALAPPDATA%\\AgentStudio\\phone\\AgentStudio-<version>.apk

The app carries the phone-link secret (topic + AES key, from the laptop's DPAPI file written by
tools/studio_link.py --pair), so EVERYTHING this script writes lives under %LOCALAPPDATA%\\AgentStudio\\phone and
\\secrets, never in the repo. The signing key (secrets\\phone-apk\\agentstudio.jks) must be KEPT: Android installs an
update only when it is signed with the same key.
"""
import hashlib, json, math, os, secrets, shutil, subprocess, sys, zipfile
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")
REPO = Path(__file__).resolve().parents[2]
WWW = REPO / "mobile" / "www"
sys.path.insert(0, str(REPO / "tools"))
import studio_link  # noqa: E402

VERSION_NAME, VERSION_CODE = "1.1.0", 2     # 1.1.0 (11-Nov): alerts
PACKAGE, APP_LABEL = "com.tarek.agentstudio", "Agent Studio"
MIN_SDK, TARGET_SDK = 26, 34
LA = Path(os.environ["LOCALAPPDATA"])
OUTROOT = LA / "AgentStudio" / "phone"
WORK = OUTROOT / "build"
KEYS = LA / "AgentStudio" / "secrets" / "phone-apk"
BROKERS_WSS = ["wss://broker.emqx.io:8084/mqtt", "wss://broker.hivemq.com:8884/mqtt"]

SDK = Path(os.environ.get("ANDROID_HOME") or LA / "Android" / "Sdk")
BT = SDK / "build-tools" / "35.0.0"
ANDROID_JAR = SDK / "platforms" / "android-35" / "android.jar"
JDK_BIN = Path(shutil.which("javac")).parent if shutil.which("javac") else None
for cand in [Path("C:/Program Files/Java/jdk-23/bin")]:
    if (cand / "keytool.exe").exists():
        JDK_BIN = cand


def run(cmd, **kw):
    r = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode != 0:
        raise SystemExit(f"APK BUILD FAILED: {Path(str(cmd[0])).name}\n{r.stdout}\n{r.stderr}")
    return r.stdout


def write(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


MANIFEST = f"""<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{PACKAGE}">
    <!-- the app talks to the two encrypted relays over secure WebSockets -->
    <uses-permission android:name="android.permission.INTERNET" />
    <!-- 11-Nov alerts: show a notification, look for one with a network, and keep the 15-minute check after a restart -->
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.ACCESS_NETWORK_STATE" />
    <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED" />
    <uses-permission android:name="android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS" />
    <application android:label="@string/app_name" android:icon="@mipmap/ic_launcher" android:roundIcon="@mipmap/ic_launcher"
        android:theme="@style/AppTheme" android:supportsRtl="true" android:allowBackup="false" android:fullBackupContent="false"
        android:dataExtractionRules="@xml/no_backup" android:usesCleartextTraffic="false">
        <activity android:name=".MainActivity" android:exported="true" android:screenOrientation="portrait"
            android:windowSoftInputMode="adjustResize"
            android:configChanges="orientation|screenSize|keyboardHidden|uiMode|fontScale|density|screenLayout|smallestScreenSize">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
        <service android:name=".Notifier" android:permission="android.permission.BIND_JOB_SERVICE" android:exported="true" />
    </application>
</manifest>
"""

ACTIVITY = """package com.tarek.agentstudio;

import android.app.Activity;
import android.content.pm.ApplicationInfo;
import android.content.res.Configuration;
import android.graphics.Color;
import android.net.Uri;
import android.os.Bundle;
import android.view.View;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.Map;

/** Agent Studio on Tarek's phone. The screens ship inside the APK (assets/www), served from a private https origin;
 *  the only network traffic is the encrypted MQTT-over-WebSocket link to the laptop (WebSockets bypass this client). */
public class MainActivity extends Activity {
    private static final String HOST = "appassets.androidplatform.net";
    private WebView web;
    private static final Map<String, String> MIME = new HashMap<>();
    static {
        MIME.put("html", "text/html"); MIME.put("js", "text/javascript"); MIME.put("css", "text/css");
        MIME.put("json", "application/json"); MIME.put("png", "image/png"); MIME.put("svg", "image/svg+xml");
        MIME.put("woff2", "font/woff2");
    }

    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        WebView.setWebContentsDebuggingEnabled((getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0);
        web = new WebView(this);
        boolean dark = (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES;
        web.setBackgroundColor(Color.parseColor(dark ? "#0B181B" : "#F5F1EA"));
        web.setOverScrollMode(View.OVER_SCROLL_NEVER);
        setContentView(web);
        WebSettings s = web.getSettings();
        s.setJavaScriptEnabled(true);
        s.setDomStorageEnabled(true);
        s.setAllowFileAccess(false);
        s.setAllowContentAccess(false);
        s.setGeolocationEnabled(false);
        s.setSupportMultipleWindows(false);
        s.setSupportZoom(false);
        s.setTextZoom(textZoom());
        web.setWebViewClient(new LocalClient());
        // 11-Nov alerts: the notification channel, the background check, and the permission Android 13+ asks for
        Notifier.channel(this);
        Notifier.schedule(this);
        new Thread(() -> {      // also look once whenever the app opens (the background check can be held back by power saving)
            try { Notifier.check(getApplicationContext()); } catch (Throwable ex) { android.util.Log.w("ASNotify", "open check failed: " + ex); }
        }, "as-notify-open").start();
        // power saving stops background checks unless Tarek allows this app to run in the background: ask him once
        try {
            android.os.PowerManager pm = (android.os.PowerManager) getSystemService(POWER_SERVICE);
            android.content.SharedPreferences np = getSharedPreferences("notify", MODE_PRIVATE);
            if (pm != null && !pm.isIgnoringBatteryOptimizations(getPackageName()) && !np.getBoolean("asked_battery", false)) {
                np.edit().putBoolean("asked_battery", true).apply();
                startActivity(new android.content.Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                        Uri.parse("package:" + getPackageName())));
            }
        } catch (Exception ignored) { }
        if (android.os.Build.VERSION.SDK_INT >= 33
                && checkSelfPermission("android.permission.POST_NOTIFICATIONS") != android.content.pm.PackageManager.PERMISSION_GRANTED)
            requestPermissions(new String[] {"android.permission.POST_NOTIFICATIONS"}, 1);
        web.addJavascriptInterface(new Object() {
            @android.webkit.JavascriptInterface public void seen(String n) {
                try { Notifier.markSeen(getApplicationContext(), Long.parseLong(n)); } catch (Exception ignored) { }
            }
        }, "ASNative");
        web.setWebChromeClient(new WebChromeClient());
        if (state != null) web.restoreState(state); else web.loadUrl("https://" + HOST + "/index.html");
    }

    private int textZoom() {
        int pct = Math.round(getResources().getConfiguration().fontScale * 100f);
        return Math.max(100, Math.min(135, pct));
    }

    @Override public void onConfigurationChanged(Configuration c) { super.onConfigurationChanged(c); if (web != null) web.getSettings().setTextZoom(textZoom()); }
    @Override protected void onSaveInstanceState(Bundle out) { super.onSaveInstanceState(out); web.saveState(out); }

    @Override
    public void onBackPressed() {
        web.evaluateJavascript("(window.__androidBack && window.__androidBack()) ? '1' : '0'", v -> {
            if (!"\\"1\\"".equals(v)) moveTaskToBack(true);
        });
    }

    private class LocalClient extends WebViewClient {
        @Override
        public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest req) {
            Uri u = req.getUrl();
            if (!HOST.equals(u.getHost()))
                return new WebResourceResponse("text/plain", "utf-8", 403, "Blocked", null, new ByteArrayInputStream(new byte[0]));
            String path = u.getPath();
            if (path == null || path.isEmpty() || path.equals("/")) path = "/index.html";
            if (path.contains("..")) return missing();
            try {
                InputStream in = getAssets().open("www" + path);
                String ext = path.substring(path.lastIndexOf('.') + 1).toLowerCase();
                String mime = MIME.containsKey(ext) ? MIME.get(ext) : "application/octet-stream";
                Map<String, String> h = new HashMap<>();
                h.put("Cache-Control", "no-cache");
                return new WebResourceResponse(mime, mime.startsWith("text/") ? "utf-8" : null, 200, "OK", h, in);
            } catch (IOException e) { return missing(); }
        }
        private WebResourceResponse missing() { return new WebResourceResponse("text/plain", "utf-8", 404, "Not Found", null, new ByteArrayInputStream(new byte[0])); }
        @Override public boolean shouldOverrideUrlLoading(WebView v, WebResourceRequest r) { return !HOST.equals(r.getUrl().getHost()); }
    }
}
"""


def icon(px):
    """Six agent-coloured dots around a white centre on the Agent Studio teal."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, px - 1, px - 1], radius=int(px * 0.24), fill=(0, 49, 60, 255))
    cols = [(185, 122, 108), (143, 211, 204), (63, 125, 140), (216, 191, 138), (140, 207, 190), (154, 173, 255)]
    r, cx, cy, dot = px * 0.22, px / 2, px / 2, px * 0.085
    for i, c in enumerate(cols):
        a = math.pi / 2 + i * math.pi / 3
        x, y = cx + r * math.cos(a), cy - r * math.sin(a)
        d.ellipse([x - dot, y - dot, x + dot, y + dot], fill=c + (255,))
    d.ellipse([cx - dot * .8, cy - dot * .8, cx + dot * .8, cy + dot * .8], fill=(255, 255, 255, 255))
    return img


def make_res(res):
    if res.exists():
        shutil.rmtree(res)
    for folder, px in {"mdpi": 48, "hdpi": 72, "xhdpi": 96, "xxhdpi": 144, "xxxhdpi": 192}.items():
        (res / f"mipmap-{folder}").mkdir(parents=True)
        icon(px).save(res / f"mipmap-{folder}" / "ic_launcher.png")
    write(res / "values" / "strings.xml", f'<?xml version="1.0" encoding="utf-8"?>\n<resources>\n  <string name="app_name">{APP_LABEL}</string>\n</resources>\n')
    write(res / "values" / "styles.xml", '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
          '  <style name="AppTheme" parent="android:Theme.Material.Light.NoActionBar">\n'
          '    <item name="android:statusBarColor">#FFFFFF</item>\n    <item name="android:windowLightStatusBar">true</item>\n'
          '    <item name="android:windowBackground">@drawable/bg</item>\n    <item name="android:navigationBarColor">#FFFFFF</item>\n'
          '  </style>\n</resources>\n')
    write(res / "values-night" / "styles.xml", '<?xml version="1.0" encoding="utf-8"?>\n<resources>\n'
          '  <style name="AppTheme" parent="android:Theme.Material.NoActionBar">\n'
          '    <item name="android:statusBarColor">#111F23</item>\n    <item name="android:windowBackground">@drawable/bg</item>\n'
          '    <item name="android:navigationBarColor">#111F23</item>\n  </style>\n</resources>\n')
    write(res / "drawable" / "bg.xml", '<?xml version="1.0" encoding="utf-8"?>\n<color xmlns:android="http://schemas.android.com/apk/res/android" android:color="#F5F1EA" />\n')
    domains = "".join(f'    <exclude domain="{d}" path="." />\n' for d in ["root", "file", "database", "sharedpref", "external"])
    write(res / "xml" / "no_backup.xml", '<?xml version="1.0" encoding="utf-8"?>\n<data-extraction-rules>\n'
          f'  <cloud-backup>\n{domains}  </cloud-backup>\n  <device-transfer>\n{domains}  </device-transfer>\n</data-extraction-rules>\n')


def ensure_key():
    ks, pw = KEYS / "agentstudio.jks", KEYS / "keystore-password.txt"
    if ks.exists():
        return ks, pw
    KEYS.mkdir(parents=True, exist_ok=True)
    pw.write_text(secrets.token_urlsafe(24), encoding="utf-8")
    p = pw.read_text(encoding="utf-8").strip()
    run([JDK_BIN / "keytool.exe", "-genkeypair", "-keystore", ks, "-storetype", "PKCS12", "-alias", "agentstudio", "-keyalg", "RSA",
         "-keysize", "3072", "-validity", "10000", "-dname", "CN=Agent Studio Phone, O=Tarek, C=EG", "-storepass", p, "-keypass", p])
    return ks, pw


def main():
    secret = studio_link.load_secret()
    if not secret:
        raise SystemExit("not paired: run  python tools/studio_link.py --pair  first")
    for tool in [BT / "aapt2.exe", BT / "d8.bat", BT / "zipalign.exe", BT / "apksigner.bat", ANDROID_JAR]:
        if not tool.exists():
            raise SystemExit(f"missing Android tool: {tool}")
    if WORK.exists():
        shutil.rmtree(WORK)
    www = WORK / "assets" / "www"
    shutil.copytree(WWW, www)
    (www / "fonts").mkdir(exist_ok=True)
    for f in ("noto-sans-arabic-wght.woff2", "noto-sans-latin-wght.woff2"):
        shutil.copy2(REPO / "web" / "vendor" / f, www / "fonts" / f)
    write(www / "link.js", "window.LINK=" + json.dumps({**secret, "brokers": BROKERS_WSS}) + ";\n")
    write(WORK / "AndroidManifest.xml", MANIFEST)
    write(WORK / "src" / "com" / "tarek" / "agentstudio" / "MainActivity.java", ACTIVITY)
    for f in (REPO / "mobile" / "apk" / "java").glob("*.java"):     # 11-Nov: Notifier + LinkPeek (alerts)
        shutil.copy2(f, WORK / "src" / "com" / "tarek" / "agentstudio" / f.name)
    out = WORK / "out"
    out.mkdir()
    make_res(out / "res")
    run([BT / "aapt2.exe", "compile", "--dir", out / "res", "-o", out / "res.zip"])
    run([BT / "aapt2.exe", "link", "-o", out / "base.apk", "-I", ANDROID_JAR, "--manifest", WORK / "AndroidManifest.xml",
         "-A", WORK / "assets", "--java", out / "gen", "--min-sdk-version", MIN_SDK, "--target-sdk-version", TARGET_SDK,
         "--version-code", VERSION_CODE, "--version-name", VERSION_NAME, "--auto-add-overlay", out / "res.zip"])
    srcs = [str(p) for p in (WORK / "src").rglob("*.java")] + [str(p) for p in (out / "gen").rglob("*.java")]
    run([JDK_BIN / "javac.exe", "--release", "17", "-encoding", "UTF-8", "-nowarn", "-classpath", ANDROID_JAR, "-d", out / "classes", *srcs])
    (out / "dex").mkdir()
    run([BT / "d8.bat", "--release", "--min-api", MIN_SDK, "--lib", ANDROID_JAR, "--output", out / "dex",
         *[str(p) for p in (out / "classes").rglob("*.class")]])
    with zipfile.ZipFile(out / "base.apk", "a", compression=zipfile.ZIP_DEFLATED) as z:
        z.write(out / "dex" / "classes.dex", "classes.dex")
    run([BT / "zipalign.exe", "-p", "-f", "4", out / "base.apk", out / "aligned.apk"])
    ks, pw = ensure_key()
    final = OUTROOT / f"AgentStudio-{VERSION_NAME}.apk"
    run([BT / "apksigner.bat", "sign", "--ks", ks, "--ks-key-alias", "agentstudio", "--ks-pass", f"file:{pw}", "--out", final, out / "aligned.apk"])
    verify = run([BT / "apksigner.bat", "verify", "--verbose", final])
    Path(str(final) + ".idsig").unlink(missing_ok=True)
    print(json.dumps({"apk": str(final), "bytes": final.stat().st_size, "sha256": hashlib.sha256(final.read_bytes()).hexdigest()[:16],
                      "version": VERSION_NAME, "topic_fingerprint": secret["topic"][-6:],
                      "verified": [l for l in verify.splitlines() if l.startswith("Verified using")]}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
