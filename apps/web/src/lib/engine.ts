/**
 * The fix engine's address, built into the pages. Set NEXT_PUBLIC_ENGINE_URL to an empty string to
 * build a site that has no engine yet: the upload page and the review console are then a 404 and
 * the security policy names no other site (ADR 23).
 */
export const ENGINE_URL = process.env.NEXT_PUBLIC_ENGINE_URL ?? "http://localhost:8000";

export const HAS_ENGINE = ENGINE_URL !== "";
