import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { BackupError, fromBase64, unseal, weeklyKey } from "../src/backup";

const hex = (s: string) => Uint8Array.from(s.match(/../g)!, (b) => parseInt(b, 16));
// password, key, salt, iv, text, file: android/app/src/test/.../BackupTest.java makes the file from the same lines
const [password, key, , , text, file] = readFileSync(new URL("./weekly-backup.txt", import.meta.url), "utf8").trim().split("\n") as [string, string, string, string, string, string];

describe("the weekly backup that the phone writes", () => {
  it("opens with the password, and only with it", async () => {
    const { manifest, data } = await unseal(hex(file), password);
    expect(data).toEqual(JSON.parse(JSON.parse(text).text));
    expect(manifest.version).toBe("0.2.70");
    await expect(unseal(hex(file), password + "x")).rejects.toThrow(new BackupError("WRONG_PASSWORD"));
  });

  it("gets a key that belongs to the password, a new salt each time, and no password", async () => {
    const a = await weeklyKey(password), b = await weeklyKey(password);
    expect(fromBase64(a.key)).toHaveLength(32);
    expect(fromBase64(a.salt)).toHaveLength(16);
    expect(a.salt).not.toBe(b.salt);
    expect(a.key).not.toBe(b.key);
    expect(JSON.stringify(a)).not.toContain(password);
    await expect(weeklyKey("short")).rejects.toThrow(new BackupError("PASSWORD_TOO_SHORT"));
    expect(key).toHaveLength(64);
  });
});
