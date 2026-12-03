// The only place the Worker reads its environment (spec: docs/spec/services/worker.md §7).
// Invalid configuration fails closed: every request gets a 500 and nothing is forwarded.
import { z } from 'zod';

export interface Env {
  API_ORIGIN: string;
  DASHBOARD_ORIGIN: string;
  SIGNATURE_MAX_AGE_S?: string;
  MAX_BODY_BYTES?: string;
  REPORT_HMAC_SECRET: string;
  WORKER_FORWARD_TOKEN: string;
  INGEST_LIMITER: RateLimit;
  READ_LIMITER: RateLimit;
}

const MIN_SECRET_LENGTH = 32;

const origin = (allowHttpLocalhost: boolean) =>
  z
    .url()
    .transform((value) => new URL(value))
    .refine(
      (url) =>
        url.protocol === 'https:' ||
        (allowHttpLocalhost && url.protocol === 'http:' && url.hostname === 'localhost'),
      'must use https',
    )
    .refine((url) => !url.hostname.endsWith('.invalid'), 'placeholder origin: set the real value')
    .transform((url) => url.origin);

const intFromString = (fallback: number, min: number, max: number) =>
  z
    .string()
    .regex(/^\d+$/)
    .transform(Number)
    .pipe(z.number().int().min(min).max(max))
    .optional()
    .transform((value) => value ?? fallback);

const limiter = z.custom<RateLimit>(
  (value) => typeof (value as { limit?: unknown } | null)?.limit === 'function',
  'rate limit binding missing',
);

const envSchema = z.object({
  API_ORIGIN: origin(true),
  DASHBOARD_ORIGIN: origin(true),
  SIGNATURE_MAX_AGE_S: intFromString(300, 30, 3600),
  MAX_BODY_BYTES: intFromString(1_048_576, 1024, 10 * 1024 * 1024),
  REPORT_HMAC_SECRET: z.string().min(MIN_SECRET_LENGTH),
  WORKER_FORWARD_TOKEN: z.string().min(MIN_SECRET_LENGTH),
  INGEST_LIMITER: limiter,
  READ_LIMITER: limiter,
});

export type Config = z.infer<typeof envSchema>;

export type ConfigResult = { ok: true; config: Config } | { ok: false; invalidKeys: string[] };

export function parseEnv(env: Env): ConfigResult {
  const result = envSchema.safeParse(env);
  if (result.success) {
    return { ok: true, config: result.data };
  }
  // Only the names of invalid keys are reported, never their values.
  return { ok: false, invalidKeys: [...new Set(result.error.issues.map((issue) => String(issue.path[0])))] };
}
