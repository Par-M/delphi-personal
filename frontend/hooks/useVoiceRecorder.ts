"use client";
import { useEffect, useRef, useState } from "react";

type Permission = "unknown" | "granted" | "denied";

export function useVoiceRecorder(onRecorded: (blob: Blob) => void, onError: (message: string) => void) {
  const [isRecording, setRecording] = useState(false);
  const [starting, setStarting] = useState(false);
  const [priming, setPriming] = useState(false);
  const [permission, setPermission] = useState<Permission>("unknown");
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const context = useRef<AudioContext | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const mounted = useRef(false);
  const startingRef = useRef(false);
  const primingRef = useRef(false);
  const streamPromise = useRef<Promise<MediaStream> | null>(null);
  const callbacks = useRef({ onRecorded, onError });
  useEffect(() => { callbacks.current = { onRecorded, onError }; });
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (timer.current) clearTimeout(timer.current);
      if (recorder.current) {
        recorder.current.onstop = null;
        recorder.current.ondataavailable = null;
        if (recorder.current.state !== "inactive") recorder.current.stop();
      }
      stream.current?.getTracks().forEach(track => track.stop());
      stream.current = null;
      void context.current?.close();
    };
  }, []);

  function hasLiveStream() {
    return Boolean(stream.current?.getAudioTracks().some(track => track.readyState === "live"));
  }

  async function acquireStream() {
    if (hasLiveStream()) return stream.current as MediaStream;
    if (streamPromise.current) return streamPromise.current;
    const pending = navigator.mediaDevices
      .getUserMedia({ audio: true })
      .then(media => {
        stream.current = media;
        return media;
      })
      .finally(() => { streamPromise.current = null; });
    streamPromise.current = pending;
    return pending;
  }

  // Ask for microphone access as soon as the practice screen appears. Keeping
  // the stream alive means the first words are captured the moment recording
  // starts, instead of being lost behind the browser permission prompt.
  async function ensureContext() {
    if (typeof window === "undefined") return null;
    if (!context.current || context.current.state === "closed") context.current = new AudioContext();
    if (context.current.state === "suspended") {
      try { await context.current.resume(); } catch { /* playback may still be blocked without a gesture */ }
    }
    return context.current;
  }

  async function prime() {
    if (primingRef.current || hasLiveStream()) return true;
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) return false;
    primingRef.current = true;
    setPriming(true);
    try {
      // Creating/resuming the audio context during this user-driven flow makes
      // Delphi's spoken replies audible when the scenario loads.
      await ensureContext();
      const media = await acquireStream();
      if (!mounted.current) {
        media.getTracks().forEach(track => track.stop());
        return false;
      }
      setPermission("granted");
      return true;
    } catch {
      if (mounted.current) setPermission("denied");
      return false;
    } finally {
      primingRef.current = false;
      if (mounted.current) setPriming(false);
    }
  }

  function release() {
    if (recorder.current?.state === "recording") return;
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
  }

  function stop() {
    if (timer.current) clearTimeout(timer.current);
    if (recorder.current?.state === "recording") recorder.current.stop();
    setRecording(false);
  }

  async function start() {
    if (startingRef.current || recorder.current?.state === "recording") return;
    startingRef.current = true;
    setStarting(true);
    try {
      // The audio context is only needed to play Delphi's replies. Do not block
      // recording on resuming it: an auto-started recording can begin without a
      // user gesture, while some browsers keep a non-gesture context suspended.
      await ensureContext();
      const media = await acquireStream();
      if (!mounted.current) { media.getTracks().forEach(track => track.stop()); return; }
      setPermission("granted");
      const mimeType = ["audio/webm;codecs=opus", "audio/mp4", "audio/ogg;codecs=opus"].find(type => MediaRecorder.isTypeSupported(type));
      const rec = new MediaRecorder(media, { ...(mimeType ? { mimeType } : {}), audioBitsPerSecond: 64000 });
      recorder.current = rec;
      const chunks: Blob[] = [];
      let bytes = 0;
      rec.ondataavailable = event => {
        chunks.push(event.data);
        bytes += event.data.size;
        if (bytes > 3.5 * 1024 * 1024 && rec.state === "recording") stop();
      };
      rec.onstop = () => {
        media.getTracks().forEach(track => track.stop());
        stream.current = null;
        if (timer.current) clearTimeout(timer.current);
        if (!mounted.current) return;
        setRecording(false);
        const blob = new Blob(chunks, { type: rec.mimeType });
        if (blob.size > 4 * 1024 * 1024) {
          callbacks.current.onError("Recording is too large. Please record a shorter response.");
          return;
        }
        callbacks.current.onRecorded(blob);
      };
      rec.onerror = () => { callbacks.current.onError("Recording failed. Please try again."); stop(); };
      rec.start(1000);
      setRecording(true);
      timer.current = setTimeout(stop, 115000);
    } catch {
      stream.current?.getTracks().forEach(track => track.stop());
      stream.current = null;
      if (mounted.current) {
        setPermission("denied");
        callbacks.current.onError("Could not start recording. Check microphone permissions.");
      }
    } finally {
      startingRef.current = false;
      if (mounted.current) setStarting(false);
    }
  }

  async function play(base64: string) {
    const ctx = await ensureContext();
    if (!ctx || ctx.state === "closed") throw new Error("Audio playback unavailable.");
    const bytes = Uint8Array.from(atob(base64), char => char.charCodeAt(0));
    const audioBuffer = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    const audio = await ctx.decodeAudioData(audioBuffer);
    if (!mounted.current) return;
    await new Promise<void>((resolve, reject) => {
      const source = ctx.createBufferSource();
      source.buffer = audio;
      source.connect(ctx.destination);
      source.onended = () => resolve();
      try {
        source.start();
      } catch (err) {
        reject(err);
      }
    });
  }
  return { isRecording, starting, priming, permission, prime, release, start, stop, play, ensureContext };
}
