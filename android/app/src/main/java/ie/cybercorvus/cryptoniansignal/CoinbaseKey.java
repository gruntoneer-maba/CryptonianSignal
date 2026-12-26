package ie.cybercorvus.cryptoniansignal;

import java.io.ByteArrayOutputStream;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.PrivateKey;
import java.security.SecureRandom;
import java.security.Signature;
import java.security.interfaces.ECPrivateKey;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.Arrays;
import java.util.Base64;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * The owner's view-only Coinbase key. It signs one token for each request, and Coinbase accepts a token only for the method and address
 * written in it. Only GET and the seven addresses below can ever be written in one, so no token from here can place an order,
 * whatever the key may do. Coinbase calls this format ES256: https://docs.cdp.coinbase.com/coinbase-app/authentication-authorization/api-key-authentication
 */
public final class CoinbaseKey {
    private static final List<String> READABLE = Arrays.asList("key_permissions", "accounts", "cfm/balance_summary", "cfm/positions", "orders/historical/fills",
            "products", "transaction_summary");
    private static final int LIFE = 120, HALF = 32;     // seconds, and the bytes in each half of a signature
    private static final String ID = "[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}";
    private static final Pattern NAME = Pattern.compile("organizations/" + ID + "/apiKeys/" + ID);
    private static final Pattern PEM = Pattern.compile("-----BEGIN (EC )?PRIVATE KEY-----([A-Za-z0-9+/=\\s]{40,1000})-----END (EC )?PRIVATE KEY-----");
    private static final Pattern OTHER_KIND = Pattern.compile("\"privateKey\"\\s*:\\s*\"[A-Za-z0-9+/]{80,90}={0,2}\"");
    private static final byte[] P256 = {0x30, 0x13, 0x06, 0x07, 0x2a, (byte) 0x86, 0x48, (byte) 0xce, 0x3d, 0x02, 0x01, 0x06, 0x08, 0x2a, (byte) 0x86, 0x48, (byte) 0xce, 0x3d, 0x03, 0x01, 0x07};

    /** The message is a code that the screens translate. It never holds any part of the key. */
    static final class Unusable extends Exception {
        Unusable(String code) {
            super(code);
        }
    }

    private final String name;
    private final PrivateKey secret;

    private CoinbaseKey(String name, PrivateKey secret) {
        this.name = name;
        this.secret = secret;
    }

    /** Finds the key in what Coinbase gives: the downloaded file, or its two parts pasted in any order. */
    static CoinbaseKey read(String text) throws Unusable {
        String plain = text.replace("\\n", "\n").replace("\\/", "/");
        Matcher name = NAME.matcher(plain), pem = PEM.matcher(plain);
        if (!pem.find()) {
            throw new Unusable(OTHER_KIND.matcher(plain).find() ? "KEY_WRONG_KIND" : "KEY_NOT_FOUND");
        }
        if (!name.find()) {
            throw new Unusable("KEY_WITHOUT_NAME");
        }
        try {
            byte[] body = Base64.getMimeDecoder().decode(pem.group(2).trim());
            PrivateKey k = KeyFactory.getInstance("EC").generatePrivate(new PKCS8EncodedKeySpec(pem.group(1) == null ? body : wrap(body)));
            if (((ECPrivateKey) k).getParams().getOrder().bitLength() != 256) {
                throw new Unusable("KEY_WRONG_KIND");
            }
            CoinbaseKey found = new CoinbaseKey(name.group(), k);
            found.token("key_permissions", 0);       // a key that can't sign should fail now, not later in the background
            return found;
        } catch (GeneralSecurityException | IllegalArgumentException | ClassCastException e) {
            throw new Unusable("KEY_NOT_FOUND");
        }
    }

    /** Java reads only PKCS 8. Coinbase writes the older form, which is the same key without its outer envelope. */
    private static byte[] wrap(byte[] key) {
        return der(0x30, new byte[]{0x02, 0x01, 0x00}, P256, der(0x04, key));
    }

    private static byte[] der(int tag, byte[]... parts) {
        ByteArrayOutputStream all = new ByteArrayOutputStream(), out = new ByteArrayOutputStream();
        for (byte[] p : parts) {
            all.write(p, 0, p.length);
        }
        out.write(tag);
        if (all.size() > 255) {
            out.write(0x82);
            out.write(all.size() >> 8);
        } else if (all.size() > 127) {
            out.write(0x81);
        }
        out.write(all.size());
        out.write(all.toByteArray(), 0, all.size());
        return out.toByteArray();
    }

    /** Called from Python, in cryptonian/account.py. */
    public String token(String path) throws GeneralSecurityException {
        return token(path, System.currentTimeMillis() / 1000);
    }

    String token(String path, long now) throws GeneralSecurityException {
        if (!READABLE.contains(path)) {
            throw new IllegalArgumentException("this app only reads");
        }
        byte[] random = new byte[16];
        new SecureRandom().nextBytes(random);
        String head = "{\"alg\":\"ES256\",\"kid\":\"" + name + "\",\"nonce\":\"" + new BigInteger(1, random).toString(16) + "\",\"typ\":\"JWT\"}";
        String body = "{\"sub\":\"" + name + "\",\"iss\":\"cdp\",\"nbf\":" + now + ",\"exp\":" + (now + LIFE)
                + ",\"uri\":\"GET api.coinbase.com/api/v3/brokerage/" + path + "\"}";
        String signed = encode(head.getBytes(StandardCharsets.UTF_8)) + "." + encode(body.getBytes(StandardCharsets.UTF_8));
        Signature s = Signature.getInstance("SHA256withECDSA");
        s.initSign(secret);
        s.update(signed.getBytes(StandardCharsets.UTF_8));
        return signed + "." + encode(halves(s.sign()));
    }

    /** Java wraps the two numbers of a signature in an envelope. A token wants them bare, 32 bytes each. */
    static byte[] halves(byte[] der) {
        int start = der[1] < 0 ? 3 : 2, first = der[start + 1], second = der[start + 3 + first];
        byte[] out = new byte[2 * HALF];
        place(Arrays.copyOfRange(der, start + 2, start + 2 + first), out, HALF);
        place(Arrays.copyOfRange(der, start + 4 + first, start + 4 + first + second), out, 2 * HALF);
        return out;
    }

    private static void place(byte[] number, byte[] out, int end) {
        int n = Math.min(number.length, HALF);       // a leading zero may make it one byte longer
        System.arraycopy(number, number.length - n, out, end - n, n);
    }

    private static String encode(byte[] b) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(b);
    }
}
