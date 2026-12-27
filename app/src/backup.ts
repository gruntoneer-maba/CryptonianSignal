/**
 * Password-protected backup of the settings and the journal.
 *
 * File: "CSBACKUP", one byte for the format version, 4 bytes for the PBKDF2 rounds, 16 bytes of salt, 12 bytes of IV,
 * then AES-256-GCM over {manifest, data}. The header is authenticated too. The password is never stored.
 */
const MAGIC = new TextEncoder().encode("CSBACKUP");
const FORMAT = 1;
const ROUNDS = 600_000;
const HEADER = MAGIC.length + 1 + 4 + 16 + 12;
const APP = "ie.cybercorvus.cryptoniansignal";
export const SHORTEST_PASSWORD = 8;

export interface Manifest {
  app: string;
  version: string;
  created: string;
  sha256: string;
}

export class BackupError extends Error {}

async function key(password: string, salt: BufferSource, rounds: number, use: KeyUsage): Promise<CryptoKey> {
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(password.normalize("NFC")), "PBKDF2", false, ["deriveKey"]);
  return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: rounds }, base, { name: "AES-GCM", length: 256 }, false, [use]);
}

async function sha256(text: string): Promise<string> {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

export async function seal(data: unknown, password: string, version: string, now = new Date()): Promise<Uint8Array<ArrayBuffer>> {
  if (password.length < SHORTEST_PASSWORD) throw new BackupError("PASSWORD_TOO_SHORT");
  const text = JSON.stringify(data);
  const manifest: Manifest = { app: APP, version, created: now.toISOString(), sha256: await sha256(text) };
  const head = new Uint8Array(HEADER);
  head.set(MAGIC);
  head[MAGIC.length] = FORMAT;
  new DataView(head.buffer).setUint32(MAGIC.length + 1, ROUNDS);
  crypto.getRandomValues(head.subarray(MAGIC.length + 5));
  const { salt, iv } = parts(head);
  const body = await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: head }, await key(password, salt, ROUNDS, "encrypt"),
    new TextEncoder().encode(JSON.stringify({ manifest, text })));
  const out = new Uint8Array(HEADER + body.byteLength);
  out.set(head);
  out.set(new Uint8Array(body), HEADER);
  return out;
}

export async function unseal(file: Uint8Array<ArrayBuffer>, password: string): Promise<{ manifest: Manifest; data: any }> {
  if (file.length <= HEADER || MAGIC.some((b, i) => file[i] !== b)) throw new BackupError("NOT_A_BACKUP");
  if (file[MAGIC.length] !== FORMAT) throw new BackupError("BACKUP_TOO_NEW");
  const head = file.slice(0, HEADER);
  const rounds = new DataView(head.buffer).getUint32(MAGIC.length + 1);
  if (rounds < 100_000 || rounds > 10_000_000) throw new BackupError("NOT_A_BACKUP");
  const { salt, iv } = parts(head);
  let plain: ArrayBuffer;
  try {
    plain = await crypto.subtle.decrypt({ name: "AES-GCM", iv, additionalData: head }, await key(password, salt, rounds, "decrypt"), file.slice(HEADER));
  } catch {
    throw new BackupError("WRONG_PASSWORD");
  }
  const { manifest, text } = JSON.parse(new TextDecoder().decode(plain)) as { manifest: Manifest; text: string };
  if (manifest.app !== APP || manifest.sha256 !== (await sha256(text))) throw new BackupError("NOT_A_BACKUP");
  return { manifest, data: JSON.parse(text) };
}

function parts(head: Uint8Array<ArrayBuffer>) {
  const at = MAGIC.length + 5;
  return { salt: head.slice(at, at + 16), iv: head.slice(at + 16, at + 28) };
}

/** For the weekly backup. The phone gets the key made from the password, never the password. The salt stays the same from week to week, the IV doesn't. */
export async function weeklyKey(password: string): Promise<{ key: string; salt: string; rounds: number }> {
  if (password.length < SHORTEST_PASSWORD) throw new BackupError("PASSWORD_TOO_SHORT");
  const salt = crypto.getRandomValues(new Uint8Array(16));
  const base = await crypto.subtle.importKey("raw", new TextEncoder().encode(password.normalize("NFC")), "PBKDF2", false, ["deriveBits"]);
  const bits = await crypto.subtle.deriveBits({ name: "PBKDF2", hash: "SHA-256", salt, iterations: ROUNDS }, base, 256);
  return { key: toBase64(new Uint8Array(bits)), salt: toBase64(salt), rounds: ROUNDS };
}

export function toBase64(bytes: Uint8Array): string {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

export function fromBase64(text: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
}
