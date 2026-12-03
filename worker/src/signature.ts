// HMAC-SHA256 report signature check (ADR 0002). Mirror of gatekeeper/signing.py.
// crypto.subtle.verify compares in constant time.

export type VerifyResult = { ok: true } | { ok: false; reason: string };

export interface VerifyInput {
  secret: string;
  body: Uint8Array;
  timestamp: string | null;
  signature: string | null;
  nowS: number;
  maxAgeS: number;
}

const TIMESTAMP = /^\d{1,12}$/;
const SIGNATURE = /^sha256=([0-9a-f]{64})$/;

function hexToBytes(hex: string): Uint8Array<ArrayBuffer> {
  const bytes = new Uint8Array(hex.length / 2);
  for (let i = 0; i < bytes.length; i += 1) {
    bytes[i] = Number.parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return bytes;
}

export async function verifySignature(input: VerifyInput): Promise<VerifyResult> {
  const { timestamp, signature } = input;
  if (!timestamp || !signature) {
    return { ok: false, reason: 'missing' };
  }
  if (!TIMESTAMP.test(timestamp)) {
    return { ok: false, reason: 'timestamp' };
  }
  const match = SIGNATURE.exec(signature);
  if (!match?.[1]) {
    return { ok: false, reason: 'format' };
  }
  if (Math.abs(input.nowS - Number(timestamp)) > input.maxAgeS) {
    return { ok: false, reason: 'expired' };
  }
  const encoder = new TextEncoder();
  const prefix = encoder.encode(`${timestamp}.`);
  const message = new Uint8Array(prefix.length + input.body.length);
  message.set(prefix, 0);
  message.set(input.body, prefix.length);
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(input.secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['verify'],
  );
  const valid = await crypto.subtle.verify('HMAC', key, hexToBytes(match[1]), message);
  return valid ? { ok: true } : { ok: false, reason: 'mismatch' };
}
