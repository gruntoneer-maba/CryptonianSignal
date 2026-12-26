package ie.cybercorvus.cryptoniansignal;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertThrows;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.security.KeyPair;
import java.security.KeyPairGenerator;
import java.security.Signature;
import java.security.spec.ECGenParameterSpec;
import java.util.Arrays;
import java.util.Base64;

/** Every key here is made for the test and forgotten. */
public class CoinbaseKeyTest {
    private static final String NAME = "organizations/11111111-2222-3333-4444-555555555555/apiKeys/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee";

    private static KeyPair pair(String curve) throws Exception {
        KeyPairGenerator g = KeyPairGenerator.getInstance("EC");
        g.initialize(new ECGenParameterSpec(curve));
        return g.generateKeyPair();
    }

    private static String pem(String kind, byte[] body) {
        return "-----BEGIN " + kind + "-----\n" + Base64.getMimeEncoder(64, "\n".getBytes(StandardCharsets.UTF_8)).encodeToString(body) + "\n-----END " + kind + "-----\n";
    }

    /** The older form that Coinbase writes: the part of PKCS 8 inside the envelope. */
    private static byte[] inner(byte[] pkcs8) {
        for (int i = 2; i < pkcs8.length - 1; i++) {
            if (pkcs8[i] == 0x04 && pkcs8[i + 1] == pkcs8.length - i - 2 && pkcs8[i + 2] == 0x30) {
                return Arrays.copyOfRange(pkcs8, i + 2, pkcs8.length);
            }
        }
        throw new AssertionError("no key inside");
    }

    private static String file(String pem) {
        return "{\"name\": \"" + NAME + "\", \"privateKey\": \"" + pem.replace("\n", "\\n") + "\"}";
    }

    private static boolean verifies(KeyPair pair, String token) throws Exception {
        String[] part = token.split("\\.");
        byte[] bare = Base64.getUrlDecoder().decode(part[2]);
        assertEquals(64, bare.length);
        Signature s = Signature.getInstance("SHA256withECDSAinP1363Format");
        s.initVerify(pair.getPublic());
        s.update((part[0] + "." + part[1]).getBytes(StandardCharsets.UTF_8));
        return s.verify(bare);
    }

    private static String text(String token, int part) {
        return new String(Base64.getUrlDecoder().decode(token.split("\\.")[part]), StandardCharsets.UTF_8);
    }

    private static String refused(String text) {
        return assertThrows(CoinbaseKey.Unusable.class, () -> CoinbaseKey.read(text)).getMessage();
    }

    @Test
    public void theDownloadedFileSignsTokensThatVerify() throws Exception {
        for (int i = 0; i < 300; i++) {             // short and long numbers in a signature are rare, so try many
            KeyPair pair = pair("secp256r1");
            assertTrue(verifies(pair, CoinbaseKey.read(file(pem("EC PRIVATE KEY", inner(pair.getPrivate().getEncoded())))).token("accounts", 1_800_000_000)));
        }
    }

    @Test
    public void pastedPartsWorkInAnyOrderAndForm() throws Exception {
        KeyPair pair = pair("secp256r1");
        String old = pem("EC PRIVATE KEY", inner(pair.getPrivate().getEncoded())), modern = pem("PRIVATE KEY", pair.getPrivate().getEncoded());
        for (String text : new String[]{NAME + "\n" + old, old + NAME, modern + " " + NAME, NAME + " " + old.replace("\n", "\\n"), file(modern), NAME + old.replace("\n", " ")}) {
            assertTrue(text, verifies(pair, CoinbaseKey.read(text).token("cfm/positions", 1_800_000_000)));
        }
    }

    @Test
    public void aTokenSaysOnlyWhatCoinbaseAsksFor() throws Exception {
        KeyPair pair = pair("secp256r1");
        String token = CoinbaseKey.read(file(pem("PRIVATE KEY", pair.getPrivate().getEncoded()))).token("orders/historical/fills", 1_800_000_000);
        assertTrue(text(token, 0).matches("\\{\"alg\":\"ES256\",\"kid\":\"" + NAME + "\",\"nonce\":\"[0-9a-f]+\",\"typ\":\"JWT\"}"));
        assertEquals("{\"sub\":\"" + NAME + "\",\"iss\":\"cdp\",\"nbf\":1800000000,\"exp\":1800000120,"
                + "\"uri\":\"GET api.coinbase.com/api/v3/brokerage/orders/historical/fills\"}", text(token, 1));
    }

    @Test
    public void nothingButReadingCanBeSigned() throws Exception {
        CoinbaseKey key = CoinbaseKey.read(file(pem("PRIVATE KEY", pair("secp256r1").getPrivate().getEncoded())));
        for (String path : new String[]{"orders", "orders/batch_cancel", "portfolios/move_funds", "cfm/sweeps/schedule", "convert/quote", "", "accounts\",\"uri\":\"POST", "accounts/../orders"}) {
            assertThrows(IllegalArgumentException.class, () -> key.token(path));
        }
    }

    @Test
    public void anythingElseIsRefusedWithAReasonThatHoldsNoKey() throws Exception {
        String good = pem("EC PRIVATE KEY", inner(pair("secp256r1").getPrivate().getEncoded()));
        assertEquals("KEY_WITHOUT_NAME", refused(good));
        assertEquals("KEY_NOT_FOUND", refused(""));
        assertEquals("KEY_NOT_FOUND", refused("hello " + NAME));
        assertEquals("KEY_NOT_FOUND", refused(NAME + good.replace("KEY-----\nM", "KEY-----\nA")));
        assertEquals("KEY_WRONG_KIND", refused("{\"name\":\"x\",\"privateKey\":\"" + Base64.getEncoder().encodeToString(new byte[64]) + "\"}"));     // Ed25519
        assertEquals("KEY_WRONG_KIND", refused(NAME + pem("PRIVATE KEY", pair("secp384r1").getPrivate().getEncoded())));
    }
}
