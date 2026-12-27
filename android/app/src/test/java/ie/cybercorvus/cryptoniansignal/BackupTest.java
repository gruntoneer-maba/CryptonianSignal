package ie.cybercorvus.cryptoniansignal;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Paths;
import java.util.Arrays;
import java.util.Collections;

public class BackupTest {
    private static final long DAY = 24 * 3_600_000L, NOW = 1_800_000_000_000L;

    private static byte[] hex(String s) {
        byte[] b = new byte[s.length() / 2];
        for (int i = 0; i < b.length; i++) {
            b[i] = (byte) Integer.parseInt(s.substring(2 * i, 2 * i + 2), 16);
        }
        return b;
    }

    /** app/test/weekly.test.ts opens the same file with the password, so the app can restore what this class writes. */
    @Test
    public void theFileIsTheOneTheScreensCanOpen() throws Exception {
        String[] v = new String(Files.readAllBytes(Paths.get("../../app/test/weekly-backup.txt")), StandardCharsets.UTF_8).trim().split("\n");
        byte[] file = Backup.seal(hex(v[1]), hex(v[2]), 600_000, hex(v[3]), v[4].getBytes(StandardCharsets.UTF_8));
        assertEquals(v[5], String.format("%0" + file.length * 2 + "x", new java.math.BigInteger(1, file)));
    }

    @Test
    public void onlyTheOldestWeeklyFilesGo() {
        String w = "CryptonianSignal-weekly-2027-01-";
        assertEquals(Arrays.asList(w + "01.csbackup", w + "08 (1).csbackup"), Backup.tooMany(Arrays.asList(w + "29.csbackup", w + "08.csbackup", w + "08 (1).csbackup",
                "CryptonianSignal-backup-2020-01-01.csbackup", "holiday.jpg", null, w + "15.csbackup", w + "01.csbackup", w + "22.csbackup")));
        assertEquals(Collections.emptyList(), Backup.tooMany(Arrays.asList(w + "01.csbackup", w + "02.csbackup", w + "03.csbackup", w + "04.csbackup")));
    }

    @Test
    public void itIsDueAfterAWeekAndAFailureIsTriedAgainLater() {
        assertTrue(Backup.due(0, 0, NOW));
        assertFalse(Backup.due(NOW - 6 * DAY, NOW - 6 * DAY, NOW));
        assertTrue(Backup.due(NOW - 7 * DAY, NOW - 7 * DAY, NOW));
        assertFalse(Backup.due(NOW - 9 * DAY, NOW - 3_600_000L, NOW));
        assertTrue(Backup.due(NOW - 9 * DAY, NOW - DAY, NOW));
        assertTrue("the clock was set back", Backup.due(NOW + DAY, NOW + DAY, NOW));
    }
}
