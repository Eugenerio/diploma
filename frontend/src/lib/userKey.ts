const KEY = "lps.user_key";

/** Returns a stable per-device UUID, lazily created on first call. */
export function getUserKey(): string {
  if (typeof window === "undefined") return "server";
  const stored = window.localStorage.getItem(KEY);
  if (stored) return stored;
  const v: string =
    (typeof crypto !== "undefined" && crypto.randomUUID?.())
    || `u-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  window.localStorage.setItem(KEY, v);
  return v;
}
