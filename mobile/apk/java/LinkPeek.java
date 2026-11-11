package com.tarek.agentstudio;

import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.EOFException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.Base64;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;
import javax.net.ssl.SSLSocket;
import javax.net.ssl.SSLSocketFactory;

/**
 * 11-Nov-2026 (Tarek: phone alerts, "ضيف 2 و 3"). One short look at the laptop's retained "notify" message:
 * connect to a relay over TLS, subscribe to one topic, read the retained message, decrypt it, disconnect.
 * Plain Java on purpose (no Android classes), so the same code is checked on the laptop against the real relays.
 * The relay only ever carries AES-256-GCM ciphertext; the key never leaves the app.
 */
public final class LinkPeek {
    private LinkPeek() { }

    /** The decrypted JSON text of the retained message on topic/channel, or null when there is none in time. */
    public static String fetch(String host, int port, String topic, String channel, byte[] key, int timeoutMs) throws Exception {
        String full = topic + "/" + channel;
        SSLSocket sock = (SSLSocket) SSLSocketFactory.getDefault().createSocket();
        try {
            sock.connect(new InetSocketAddress(host, port), timeoutMs);
            sock.setSoTimeout(timeoutMs);
            javax.net.ssl.SSLParameters p = sock.getSSLParameters();
            p.setEndpointIdentificationAlgorithm("HTTPS");          // check the relay's certificate name
            sock.setSSLParameters(p);
            sock.startHandshake();
            OutputStream out = sock.getOutputStream();
            DataInputStream in = new DataInputStream(sock.getInputStream());

            byte[] id = ("as-phone-n-" + Long.toHexString(new SecureRandom().nextLong())).getBytes(StandardCharsets.UTF_8);
            ByteArrayOutputStream c = new ByteArrayOutputStream();
            c.write(new byte[] {0, 4, 'M', 'Q', 'T', 'T', 4, 2, 0, 30});      // MQTT 3.1.1, clean session, keep-alive 30 s
            str(c, id);
            packet(out, 0x10, c.toByteArray());
            int[] h = header(in);
            byte[] ack = body(in, h[1]);
            if ((h[0] & 0xF0) != 0x20 || ack.length < 2 || ack[1] != 0) throw new IllegalStateException("relay refused the connection");

            ByteArrayOutputStream s = new ByteArrayOutputStream();
            s.write(0); s.write(1);                                              // packet id 1
            str(s, full.getBytes(StandardCharsets.UTF_8));
            s.write(0);                                                          // QoS 0
            packet(out, 0x82, s.toByteArray());

            long end = System.currentTimeMillis() + timeoutMs;
            while (System.currentTimeMillis() < end) {
                h = header(in);
                byte[] b = body(in, h[1]);
                if ((h[0] & 0xF0) != 0x30) continue;                             // SUBACK and anything else
                int tl = ((b[0] & 0xFF) << 8) | (b[1] & 0xFF);
                int at = 2 + tl + (((h[0] >> 1) & 3) > 0 ? 2 : 0);
                if (!new String(b, 2, tl, StandardCharsets.UTF_8).equals(full) || at >= b.length) continue;
                byte[] payload = new byte[b.length - at];
                System.arraycopy(b, at, payload, 0, payload.length);
                try { out.write(new byte[] {(byte) 0xE0, 0}); out.flush(); } catch (Exception ignored) { }
                return open(full, key, payload);
            }
            return null;
        } catch (java.net.SocketTimeoutException | EOFException none) {
            return null;                                                         // nothing retained (or a quiet relay)
        } finally {
            try { sock.close(); } catch (Exception ignored) { }
        }
    }

    /** base64(nonce 12 | ciphertext | tag 16), AES-256-GCM, associated data = the full topic. Same as studio_link.Box. */
    static String open(String fullTopic, byte[] key, byte[] payloadB64) throws Exception {
        byte[] raw = Base64.getDecoder().decode(new String(payloadB64, StandardCharsets.US_ASCII).trim());
        Cipher g = Cipher.getInstance("AES/GCM/NoPadding");
        g.init(Cipher.DECRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, raw, 0, 12));
        g.updateAAD(fullTopic.getBytes(StandardCharsets.UTF_8));
        return new String(g.doFinal(raw, 12, raw.length - 12), StandardCharsets.UTF_8);
    }

    private static void str(ByteArrayOutputStream o, byte[] b) { o.write(b.length >> 8); o.write(b.length & 0xFF); o.write(b, 0, b.length); }

    private static void packet(OutputStream out, int type, byte[] rest) throws Exception {
        ByteArrayOutputStream o = new ByteArrayOutputStream();
        o.write(type);
        int n = rest.length;
        do { int d = n % 128; n /= 128; o.write(n > 0 ? d | 0x80 : d); } while (n > 0);
        o.write(rest, 0, rest.length);
        out.write(o.toByteArray());
        out.flush();
    }

    /** {first byte, remaining length} */
    private static int[] header(DataInputStream in) throws Exception {
        int first = in.readUnsignedByte(), mult = 1, len = 0, d;
        do { d = in.readUnsignedByte(); len += (d & 127) * mult; mult *= 128; } while ((d & 128) != 0 && mult <= 128 * 128 * 128);
        if (len > 262144) throw new IllegalStateException("message too large");
        return new int[] {first, len};
    }

    private static byte[] body(InputStream in, int n) throws Exception {
        byte[] b = new byte[n];
        new DataInputStream(in).readFully(b);
        return b;
    }

    /** Laptop check: java LinkPeek host port topic keyBase64 */
    public static void main(String[] a) throws Exception {
        String r = fetch(a[0], Integer.parseInt(a[1]), a[2], "n", Base64.getDecoder().decode(a[3]), 8000);
        System.out.println(r == null ? "NONE" : r);
    }
}
