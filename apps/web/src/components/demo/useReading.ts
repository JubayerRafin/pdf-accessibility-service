"use client";

import { useEffect, useRef, useState } from "react";

type State = "stopped" | "loading" | "playing" | "paused";

/** iPhones mute Web Audio when the ring switch is off, unless the page says that it plays media. */
type WithAudioSession = Navigator & { audioSession?: { type: string } };

/**
 * Plays one saved sound file with play, pause and stop, and reports the time.
 *
 * It fetches the whole file and plays it with Web Audio, not with an <audio> element: the site's
 * host (Cloudflare's static files) doesn't answer range requests, which Safari wants before it
 * plays an <audio> source. The files are small, and nothing is fetched before the first press.
 */
export function useReading(src: string) {
  const [state, setState] = useState<State>("stopped");
  const [time, setTime] = useState(0);
  const [failed, setFailed] = useState(false);
  const context = useRef<AudioContext | null>(null);
  const node = useRef<AudioBufferSourceNode | null>(null);
  const sounds = useRef(new Map<string, AudioBuffer>());
  const from = useRef(0); // seconds into the sound where the current stretch began
  const began = useRef(0); // the context's clock at that moment
  const turn = useRef(0); // rises with every press, so a slow download can't start a stopped sound

  const silence = () => {
    turn.current++;
    if (!node.current) return;
    node.current.onended = null;
    node.current.stop();
    node.current.disconnect();
    node.current = null;
  };

  const stop = () => {
    silence();
    from.current = 0;
    setTime(0);
    setState("stopped");
    setFailed(false);
  };

  const pause = () => {
    if (node.current && context.current) from.current += context.current.currentTime - began.current;
    silence();
    setState(from.current > 0 ? "paused" : "stopped");
  };

  const play = async () => {
    silence();
    const mine = turn.current;
    setFailed(false);
    setState("loading");
    try {
      const session = (navigator as WithAudioSession).audioSession;
      if (session) session.type = "playback";
      // Made and started inside the press itself, which is when browsers allow sound.
      const ctx = (context.current ??= new AudioContext());
      const ready = ctx.resume();
      let sound = sounds.current.get(src);
      if (!sound) {
        const r = await fetch(src);
        if (!r.ok) throw new Error(`sound file: ${r.status}`);
        sound = await ctx.decodeAudioData(await r.arrayBuffer());
        sounds.current.set(src, sound);
      }
      await ready;
      if (mine !== turn.current) return;
      const n = ctx.createBufferSource();
      n.buffer = sound;
      n.connect(ctx.destination);
      n.onended = stop;
      n.start(0, from.current);
      began.current = ctx.currentTime;
      node.current = n;
      setState("playing");
    } catch {
      if (mine !== turn.current) return;
      setState("stopped");
      setFailed(true);
    }
  };

  useEffect(() => {
    if (state !== "playing") return;
    const tick = setInterval(() => {
      if (context.current) setTime(from.current + context.current.currentTime - began.current);
    }, 80);
    return () => clearInterval(tick);
  }, [state]);

  useEffect(
    () => () => {
      void context.current?.close();
      context.current = null;
    },
    [],
  );

  return { state, time, failed, play, pause, stop };
}
