"use client";

import * as Switch from "@radix-ui/react-switch";

import { useMotionPref } from "./MotionProvider";

export function ReduceMotionToggle() {
  const { reduce, setReduce } = useMotionPref();
  return (
    <div className="flex items-center gap-2">
      <label htmlFor="reduce-motion" className="cursor-pointer text-sm text-muted select-none">
        Reduce motion
      </label>
      <Switch.Root
        id="reduce-motion"
        checked={reduce}
        onCheckedChange={setReduce}
        className="relative h-7 w-12 shrink-0 cursor-pointer rounded-full border border-line bg-surface-2 data-[state=checked]:bg-button"
      >
        <Switch.Thumb className="block h-5 w-5 translate-x-1 rounded-full bg-text transition-transform duration-150 data-[state=checked]:translate-x-6" />
      </Switch.Root>
    </div>
  );
}
