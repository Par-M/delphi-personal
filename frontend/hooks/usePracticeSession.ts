"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import { parseVoiceEvent, SSEParser } from "@/lib/sse";
import { parseApiTimestamp } from "@/lib/time";
import { useVoiceRecorder } from "@/hooks/useVoiceRecorder";
import { authedFetch, APIError, API, SESSION_KEY, type SessionData } from "@/lib/api";

type Options = {
  timeLimitSeconds: number;
  storagePrefix?: string;
  /** When set, `start()` creates a session for this scenario. */
  autoScenarioId?: string;
  /** Overrides the default navigation to the report after completion. */
  onCompleted?: (reportId: string) => void | Promise<void>;
  /** Start recording automatically as soon as the timed session begins. */
  autoRecord?: boolean;
  /** Which input mode the practice opens in. */
  defaultInputMode?: "type" | "speak";
};

export function usePracticeSession({
  timeLimitSeconds,
  storagePrefix = SESSION_KEY,
  autoScenarioId,
  onCompleted,
  autoRecord = false,
  defaultInputMode = "speak",
}: Options) {
  const { isSignedIn, getToken, userId } = useAuth();
  const router = useRouter();
  const storageKey = `${storagePrefix}:${userId}`;

  const [session, setSession] = useState<SessionData | null>(null);
  const [micQuality, setMicQuality] = useState<{
    score: number;
    quality: string;
    recognized: boolean;
    rms_db: number | null;
  } | null>(null);
  const [loading, setLoading] = useState(true);
  const [creating, setCreating] = useState(false);
  const [message, setMessage] = useState("");
  const [sending, setSending] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [liveTranscript, setLiveTranscript] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [completing, setCompleting] = useState(false);
  const [now, setNow] = useState<number>(() => Date.now());
  const [inputMode, setInputMode] = useState<"type" | "speak">(defaultInputMode);
  const timedOutHandled = useRef(false);
  const autoRecordStarted = useRef(false);
  const finalVoicePending = useRef(false);

  const requestRef = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const busyRef = useRef(false);
  const pendingText = useRef<{ content: string; id: string } | null>(null);
  const pendingVoice = useRef<{ blob: Blob; id: string } | null>(null);
  const [canRetryVoice, setCanRetryVoice] = useState(false);
  const voice = useVoiceRecorder(blob => { void sendVoiceMessage(blob); }, setError);
  const { isRecording } = voice;
  const completedRef = useRef(onCompleted);
  completedRef.current = onCompleted;
  const lastSpokenTurnId = useRef<string | null>(null);
  const speakingTurnId = useRef<string | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; requestRef.current?.abort(); };
  }, []);

  useEffect(() => {
    if (!isSignedIn || !userId) return;
    const controller = new AbortController();
    const signal = controller.signal;
    const storedId = localStorage.getItem(storageKey);
    const load = async () => {
      if (!storedId) return null;
      try {
        return await authedFetch(getToken, `/conversations/${encodeURIComponent(storedId)}`, { signal }) as SessionData;
      } catch (err) {
        if (err instanceof APIError && err.status === 404) {
          localStorage.removeItem(storageKey);
          return null;
        }
        throw err;
      }
    };
    load().then(data => { if (!signal.aborted) setSession(data); })
      .catch(err => { if (!signal.aborted) setError(err.message); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [isSignedIn, getToken, userId, storageKey]);

  async function refreshSession(id: string, signal?: AbortSignal) {
    const data = await authedFetch(getToken, `/conversations/${encodeURIComponent(id)}`, { signal }) as SessionData;
    if (mounted.current) setSession(data);
    return data;
  }

  const speakText = useCallback(async (text: string) => {
    const token = await getToken();
    if (!token) throw new Error("Please sign in again.");
    const response = await fetch(`${API}/voice/tts`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(typeof body.detail === "string" ? body.detail : "Speech unavailable.");
    }
    const bytes = new Uint8Array(await response.arrayBuffer());
    let binary = "";
    for (let i = 0; i < bytes.length; i += 0x8000) {
      binary += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
    }
    await voice.play(btoa(binary));
  }, [getToken, voice]);

  const start = useCallback(async (extraBody?: Record<string, unknown>) => {
    if (!autoScenarioId || creating) return false;
    setCreating(true);
    setError(null);
    try {
      const created = await authedFetch(getToken, "/conversations", {
        method: "POST",
        body: JSON.stringify({ scenario_id: autoScenarioId, ...extraBody }),
      });
      localStorage.setItem(storageKey, created.id);
      const data = await authedFetch(getToken, `/conversations/${encodeURIComponent(created.id)}`) as SessionData;
      if (!mounted.current) return false;
      timedOutHandled.current = false;
      autoRecordStarted.current = false;
      finalVoicePending.current = false;
      setNow(Date.now());
      setSession(data);
      return true;
    } catch (err) {
      if (mounted.current) setError(err instanceof Error ? err.message : "Failed to start practice");
      return false;
    } finally {
      if (mounted.current) setCreating(false);
    }
  }, [autoScenarioId, creating, getToken, storageKey]);

  async function sendMessage() {
    if (!message.trim() || !session || busyRef.current || isRecording || voice.starting || completing) return;
    busyRef.current = true;
    const content = message.trim();
    if (pendingText.current?.content !== content) pendingText.current = { content, id: crypto.randomUUID() };
    const controller = new AbortController();
    requestRef.current = controller;
    setSending(true); setAiBusy(true); setError(null);
    try {
      await authedFetch(getToken, `/conversations/${encodeURIComponent(session.id)}/respond`, {
        method: "POST", signal: controller.signal,
        body: JSON.stringify({ content, request_id: pendingText.current.id }),
      });
      await refreshSession(session.id, controller.signal);
      if (mounted.current) setMessage("");
      pendingText.current = null;
    } catch (err) {
      if (mounted.current) setError(err instanceof Error ? err.message : "Message failed. Retry to recover your response.");
    } finally {
      busyRef.current = false;
      if (mounted.current) { setSending(false); setAiBusy(false); }
    }
  }

  async function toggleRecording() {
    if (isRecording) voice.stop();
    else if (!busyRef.current && !completing) await voice.start();
  }

  async function sendVoiceMessage(blob: Blob) {
    if (!session || busyRef.current || completing) return;
    busyRef.current = true;
    if (pendingVoice.current?.blob !== blob) pendingVoice.current = { blob, id: crypto.randomUUID() };
    const controller = new AbortController();
    requestRef.current = controller;
    setSending(true); setAiBusy(true); setError(null); setCanRetryVoice(false);
    try {
      const token = await getToken();
      if (!token) throw new Error("Please sign in again.");
      const formData = new FormData();
      formData.append("file", blob, "recording");
      formData.append("session_id", session.id);
      formData.append("request_id", pendingVoice.current.id);
      const response = await fetch(`${API}/voice/converse`, {
        method: "POST", signal: controller.signal,
        headers: { Authorization: `Bearer ${token}` }, body: formData,
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(typeof body.detail === "string" ? body.detail : "Voice request failed.");
      }
      if (!response.body) throw new Error("No voice response received.");
      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      const parser = new SSEParser();
      let finished = false;
      try {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          for (const streamEvent of parser.push(decoder.decode(value, { stream: true }))) {
            const payload = parseVoiceEvent(streamEvent);
            if (payload.event === "error") throw new Error(payload.message);
            if (payload.event === "unknown") continue;
            if (payload.event === "warning" && mounted.current) setError(payload.data);
            if (payload.event === "transcription" && mounted.current) setLiveTranscript(payload.data);
            if (payload.event === "mic_quality" && mounted.current) setMicQuality(payload.data);
            if (payload.event === "ai_response") {
              // The turn is already committed; show text before speech synthesis finishes.
              const refreshed = await refreshSession(session.id, controller.signal);
              const lastAi = [...(refreshed.turns || [])].reverse().find(t => t.speaker === "ai");
              if (lastAi) lastSpokenTurnId.current = lastAi.id;
              if (mounted.current) { setLiveTranscript(""); setAiBusy(false); }
            }
            if (payload.event === "audio" && mounted.current) {
              try { await voice.play(payload.data); }
              catch (err) {
                console.warn("Audio playback failed", err);
                // Allow the text-TTS fallback effect to try on the next render.
                lastSpokenTurnId.current = null;
                setError("Your response was saved, but audio playback failed. Tap Speak or Start speaking once to enable sound, then continue.");
              }
            }
            if (payload.event === "done") finished = true;
          }
        }
      } finally { await reader.cancel(); reader.releaseLock(); }
      if (!finished) throw new Error("Connection interrupted. Retry to recover the response.");
      await refreshSession(session.id, controller.signal);
      pendingVoice.current = null;
    } catch (err) {
      if (mounted.current) {
        setError(err instanceof Error ? err.message : "Voice request failed.");
        setCanRetryVoice(true);
      }
    } finally {
      finalVoicePending.current = false;
      busyRef.current = false;
      if (mounted.current) { setSending(false); setAiBusy(false); setLiveTranscript(""); }
    }
  }

  const completeConversation = useCallback(async (reason?: "time_expired") => {
    if (!session || completing) return;
    if (isRecording) {
      voice.stop();
    }
    busyRef.current = true;
    setCompleting(true);
    setError(null);
    try {
      const controller = new AbortController();
      requestRef.current = controller;
      const data = await authedFetch(getToken, `/conversations/${encodeURIComponent(session.id)}/complete`, {
        method: "POST",
        signal: controller.signal,
        body: reason ? JSON.stringify({ reason }) : undefined,
      });
      if (!mounted.current) return;
      if (data.report_id) {
        localStorage.removeItem(storageKey);
        const reportId = String(data.report_id);
        if (completedRef.current) await completedRef.current(reportId);
        else router.push(`/reports/${encodeURIComponent(reportId)}`);
      }
    } catch {
      if (mounted.current) {
        setError("Failed to complete the conversation. Try again.");
        setCompleting(false);
      }
      busyRef.current = false;
    }
  }, [session, completing, isRecording, voice, getToken, storageKey, router]);

  const completeRef = useRef(completeConversation);
  completeRef.current = completeConversation;

  useEffect(() => {
    if (!session || session.status !== "active") return;
    const interval = setInterval(() => {
      setNow(Date.now());
    }, 1000);
    return () => clearInterval(interval);
  }, [session]);

  // Speak the latest Delphi message (opening line / typed replies) so users can
  // hear what Delphi says, not just read it. Voice-converse replies are played
  // from the SSE audio event and are marked as spoken to avoid double playback.
  const turns = session?.turns;
  useEffect(() => {
    if (!session || !turns?.length) return;
    const lastAi = [...turns].reverse().find(t => t.speaker === "ai");
    if (!lastAi?.content) return;
    if (lastSpokenTurnId.current === lastAi.id || speakingTurnId.current === lastAi.id) return;
    speakingTurnId.current = lastAi.id;
    void (async () => {
      try {
        await speakText(lastAi.content);
        lastSpokenTurnId.current = lastAi.id;
      } catch (err) {
        console.warn("TTS playback skipped", err);
        // Keep the text visible; playback may be blocked until a user gesture.
      } finally {
        if (speakingTurnId.current === lastAi.id) speakingTurnId.current = null;
      }
    })();
  }, [session, turns, speakText]);

  const startMs = session?.created_at ? parseApiTimestamp(session.created_at) : now;
  const elapsed = Math.floor((now - startMs) / 1000);
  const timeLeft = session ? Math.max(0, timeLimitSeconds - elapsed) : timeLimitSeconds;

  useEffect(() => {
    if (!session || session.status !== "active" || timeLeft > 0) return;
    if (timedOutHandled.current) return;
    // Let a recording in progress stop and submit before completing, otherwise
    // the final words would be dropped.
    if (isRecording || sending || finalVoicePending.current) return;
    if (!session.turns.some(t => t.speaker === "user")) return;
    timedOutHandled.current = true;
    void completeRef.current("time_expired");
  }, [session, timeLeft, isRecording, sending]);

  // When the timed session begins, start recording so the user can simply talk.
  // The microphone stream is primed when the practice screen loads.
  useEffect(() => {
    if (!autoRecord) return;
    if (!session || session.status !== "active") return;
    if (autoRecordStarted.current) return;
    if (session.turns.some(t => t.speaker === "user")) return;
    if (isRecording || sending || completing || voice.starting || timeLeft <= 0) return;
    autoRecordStarted.current = true;
    void voice.start();
  }, [autoRecord, session, isRecording, sending, completing, voice, timeLeft]);

  // At the time limit, stop recording so the last words are transcribed and
  // sent before the report is generated.
  useEffect(() => {
    if (!session || session.status !== "active" || timeLeft > 0) return;
    if (isRecording) {
      finalVoicePending.current = true;
      voice.stop();
    }
  }, [session, timeLeft, isRecording, voice]);

  function newConversation() {
    if (busyRef.current || isRecording || voice.starting || completing) return;
    pendingText.current = null; pendingVoice.current = null; setCanRetryVoice(false);
    timedOutHandled.current = false;
    autoRecordStarted.current = false;
    finalVoicePending.current = false;
    setNow(Date.now());
    setSession(null);
    setMessage("");
    setError(null);
    setLiveTranscript("");
    localStorage.removeItem(storageKey);
  }

  function selectMode(mode: "type" | "speak") {
    if (mode === "type") {
      if (isRecording) voice.stop();
      else voice.release();
    } else {
      // Prime mic + audio context from this user gesture so Delphi can be heard.
      void voice.prime();
      void (async () => {
        await voice.ensureContext();
        const lastAi = [...(session?.turns || [])].reverse().find(t => t.speaker === "ai");
        if (lastAi && lastSpokenTurnId.current !== lastAi.id && speakingTurnId.current !== lastAi.id) {
          speakingTurnId.current = lastAi.id;
          try {
            await speakText(lastAi.content);
            lastSpokenTurnId.current = lastAi.id;
          } catch {
            /* Text remains visible; autoplay may still be blocked. */
          } finally {
            if (speakingTurnId.current === lastAi.id) speakingTurnId.current = null;
          }
        }
      })();
    }
    setInputMode(mode);
  }

  function clearStoredSession() {
    localStorage.removeItem(storageKey);
  }

  return {
    session,
    loading,
    creating,
    error,
    setError,
    message,
    setMessage,
    sending,
    aiBusy,
    liveTranscript,
    completing,
    timeLeft,
    inputMode,
    selectMode,
    micQuality,
    isRecording,
    voice,
    canRetryVoice,
    pendingVoice,
    start,
    sendMessage,
    sendVoiceMessage,
    toggleRecording,
    completeConversation,
    newConversation,
    clearStoredSession,
  };
}
