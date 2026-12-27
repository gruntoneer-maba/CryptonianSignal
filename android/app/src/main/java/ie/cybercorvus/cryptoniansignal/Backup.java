package ie.cybercorvus.cryptoniansignal;

import android.content.ContentResolver;
import android.content.Context;
import android.content.Intent;
import android.database.Cursor;
import android.net.Uri;
import android.provider.DocumentsContract;
import android.provider.DocumentsContract.Document;
import android.util.Base64;
import android.util.Log;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.FileNotFoundException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.SecureRandom;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Calendar;
import java.util.Date;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import javax.crypto.Cipher;
import javax.crypto.spec.GCMParameterSpec;
import javax.crypto.spec.SecretKeySpec;

/**
 * The weekly backup, written into the folder that the owner chose once.
 *
 * The file is the same as the one from app/src/backup.ts, so the app opens both. The phone never keeps the password, only the key
 * that the screen made from it, and that one encrypted by Android.
 */
final class Backup {
    static final int KEEP = 4;
    private static final long HOUR = 3_600_000L, WEEK = 7 * 24 * HOUR, AGAIN = 6 * HOUR;
    private static final String NAME = "CryptonianSignal-weekly-";
    private static final byte[] MAGIC = "CSBACKUP".getBytes(StandardCharsets.US_ASCII);

    private Backup() {}

    /** Header (name, format 1, rounds, salt, iv), then AES-256-GCM over the text. The header is authenticated too. */
    static byte[] seal(byte[] key, byte[] salt, int rounds, byte[] iv, byte[] text) throws GeneralSecurityException {
        byte[] head = java.nio.ByteBuffer.allocate(MAGIC.length + 5 + salt.length + iv.length).put(MAGIC).put((byte) 1).putInt(rounds).put(salt).put(iv).array();
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(Cipher.ENCRYPT_MODE, new SecretKeySpec(key, "AES"), new GCMParameterSpec(128, iv));
        cipher.updateAAD(head);
        byte[] body = cipher.doFinal(text), all = Arrays.copyOf(head, head.length + body.length);
        System.arraycopy(body, 0, all, head.length, body.length);
        return all;
    }

    /** The weekly files that are too many, oldest first in time. Other files, such as backups made by hand, are never named. */
    static List<String> tooMany(Iterable<String> names) {
        List<String> ours = new ArrayList<>();
        for (String n : names) {
            if (n != null && n.matches(NAME + "\\d{4}-\\d{2}-\\d{2}( \\(\\d+\\))?\\.csbackup")) {
                ours.add(n);
            }
        }
        ours.sort(null);
        return ours.subList(0, Math.max(0, ours.size() - KEEP));
    }

    static boolean due(long last, long tried, long now) {
        return (now - last >= WEEK || now < last) && (now - tried >= AGAIN || now < tried);
    }

    /** What the settings screen shows, or null if it is off. */
    static JSONObject state(Context c) {
        JSONObject s = Settings.weekly(c);
        s.remove("folder");
        s.remove("salt");
        return s.length() == 0 ? null : s;
    }

    /** Remembers the folder and writes the first backup at once, so that a mistake shows now and not in a week. Returns "" or a code. */
    static synchronized String turnOn(Context c, Uri folder, String key, String salt, int rounds) throws GeneralSecurityException, IOException, JSONException {
        String before = Settings.weekly(c).optString("folder");
        ContentResolver files = c.getContentResolver();
        files.takePersistableUriPermission(folder, Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
        if (!before.equals(folder.toString())) {
            letGo(files, before);
        }
        Settings.setBackupKey(c, key);
        Settings.setWeekly(c, new JSONObject().put("folder", folder.toString()).put("name", name(files, folder)).put("salt", salt).put("rounds", rounds));
        return now(c);
    }

    static synchronized void turnOff(Context c) throws GeneralSecurityException, IOException {
        letGo(c.getContentResolver(), Settings.weekly(c).optString("folder"));
        Settings.setBackupKey(c, "");
        Settings.setWeekly(c, new JSONObject());
    }

    private static void letGo(ContentResolver files, String folder) {
        if (!folder.isEmpty()) {
            try {
                files.releasePersistableUriPermission(Uri.parse(folder), Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_GRANT_WRITE_URI_PERMISSION);
            } catch (SecurityException e) {
                Log.i("Backup", "the folder was already out of reach");
            }
        }
    }

    /** Called after every round of recording and when the app is opened. In the background it waits for the day, because a failure is told. */
    static synchronized void ifDue(Context c, boolean background) {
        JSONObject s = Settings.weekly(c);
        long now = System.currentTimeMillis();
        int hour = Calendar.getInstance().get(Calendar.HOUR_OF_DAY);
        if (s.length() == 0 || !due(s.optLong("last"), s.optLong("tried"), now) || background && (hour < 9 || hour >= 21)) {
            return;
        }
        String problem = now(c);
        if (!problem.isEmpty() && !s.optBoolean("told")) {
            Context words = Words.in(c);
            RecorderService.alert(c, "backup", words.getString(R.string.backup_failed), words.getString(problem.equals("BACKUP_FOLDER_LOST") ? R.string.backup_folder_lost : R.string.backup_failed_help), false, "settings");
            Settings.changeWeekly(c, "told", true);
        }
    }

    /** Writes one backup and removes those that are too many. Returns "" or a code. */
    static synchronized String now(Context c) {
        JSONObject s = Settings.weekly(c);
        Settings.changeWeekly(c, "tried", System.currentTimeMillis());
        String problem;
        try {
            write(c, s);
            problem = "";
            Settings.changeWeekly(c, "last", System.currentTimeMillis());
            Settings.changeWeekly(c, "told", false);
        } catch (SecurityException | FileNotFoundException | IllegalArgumentException e) {
            Log.w("Backup", "the folder is gone", e);
            problem = "BACKUP_FOLDER_LOST";
        } catch (Exception | LinkageError e) {
            Log.e("Backup", "failed", e);
            problem = "BACKUP_FAILED";
        }
        Settings.changeWeekly(c, "problem", problem);
        return problem;
    }

    private static void write(Context c, JSONObject s) throws Exception {
        String key = Settings.backupKey(c);
        if (key.isEmpty()) {
            throw new GeneralSecurityException("no key");
        }
        String text = new JSONObject(Engine.view(c, "backup_file", new JSONObject().put("version", BuildConfig.VERSION_NAME).toString())).getString("text");
        byte[] iv = new byte[12];
        new SecureRandom().nextBytes(iv);
        byte[] file = seal(Base64.decode(key, Base64.NO_WRAP), Base64.decode(s.getString("salt"), Base64.NO_WRAP), s.getInt("rounds"), iv, text.getBytes(StandardCharsets.UTF_8));

        ContentResolver files = c.getContentResolver();
        Uri folder = Uri.parse(s.getString("folder"));
        Uri to = DocumentsContract.createDocument(files, inside(folder), "application/octet-stream", NAME + new SimpleDateFormat("yyyy-MM-dd", Locale.ROOT).format(new Date()) + ".csbackup");
        if (to == null) {
            throw new FileNotFoundException("not created");
        }
        try {
            try (OutputStream out = files.openOutputStream(to, "wt")) {
                if (out == null) {
                    throw new IOException("no output");
                }
                out.write(file);
            }
            if (!Arrays.equals(file, read(files, to))) {
                throw new IOException("the file reads back differently");
            }
        } catch (IOException | RuntimeException e) {
            try {
                DocumentsContract.deleteDocument(files, to);
            } catch (FileNotFoundException | RuntimeException gone) {
                Log.i("Backup", "the unfinished file could not be removed");
            }
            throw e;
        }
        removeOld(files, folder);
    }

    private static byte[] read(ContentResolver files, Uri from) throws IOException {
        try (InputStream in = files.openInputStream(from)) {
            ByteArrayOutputStream all = new ByteArrayOutputStream();
            byte[] part = new byte[1 << 16];
            for (int n; in != null && (n = in.read(part)) > 0; ) {
                all.write(part, 0, n);
            }
            return all.toByteArray();
        }
    }

    private static void removeOld(ContentResolver files, Uri folder) {
        try {
            Map<String, String> ids = new LinkedHashMap<>();
            Uri children = DocumentsContract.buildChildDocumentsUriUsingTree(folder, DocumentsContract.getTreeDocumentId(folder));
            try (Cursor q = files.query(children, new String[]{Document.COLUMN_DISPLAY_NAME, Document.COLUMN_DOCUMENT_ID}, null, null, null)) {
                while (q != null && q.moveToNext()) {
                    ids.put(q.getString(0), q.getString(1));
                }
            }
            for (String name : tooMany(ids.keySet())) {
                DocumentsContract.deleteDocument(files, DocumentsContract.buildDocumentUriUsingTree(folder, ids.get(name)));
            }
        } catch (FileNotFoundException | RuntimeException e) {     // the new backup is there, and that is what counts
            Log.w("Backup", "old backups could not be removed", e);
        }
    }

    private static Uri inside(Uri folder) {
        return DocumentsContract.buildDocumentUriUsingTree(folder, DocumentsContract.getTreeDocumentId(folder));
    }

    private static String name(ContentResolver files, Uri folder) {
        try (Cursor q = files.query(inside(folder), new String[]{Document.COLUMN_DISPLAY_NAME}, null, null, null)) {
            return q != null && q.moveToFirst() && q.getString(0) != null ? q.getString(0) : "";
        } catch (RuntimeException e) {
            return "";
        }
    }
}
