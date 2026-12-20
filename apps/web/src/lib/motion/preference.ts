export const STORAGE_KEY = "reduce-motion";

/** Runs before first paint (inlined in <head>) so the page never flashes motion it shouldn't. */
export const NO_FLASH_SCRIPT = `(function(){try{var s=localStorage.getItem("${STORAGE_KEY}");var r=s===null?matchMedia("(prefers-reduced-motion: reduce)").matches:s==="1";document.documentElement.dataset.motion=r?"reduce":"full"}catch(e){}})();`;

export function initialReduce(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const saved = window.localStorage.getItem(STORAGE_KEY);
    if (saved !== null) return saved === "1";
  } catch {
    /* storage blocked */
  }
  return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}
