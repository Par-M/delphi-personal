"use client";

import { useEffect, useRef, useState } from "react";
import Image from "next/image";
import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import {
  CheckIcon,
  ClockIcon,
  KeyboardIcon,
  MicIcon,
  PlayIcon,
  SparklesIcon,
  StatusDot,
} from "@/components/Icons";
import { authedFetch, SESSION_KEY } from "@/lib/api";
import { usePracticeSession } from "@/hooks/usePracticeSession";

const FIRST_PRACTICE_TIME_LIMIT_SECONDS = 60;

const FIRST_PRACTICE_PROMPT =
  "Introduce yourself and what are you looking to get out of Delphi?";

const GENTLE_POINTERS = [
  "Start with your name and a little about you.",
  "Share a conversation you'd like to feel better about.",
  "Say what you hope to get out of Delphi.",
];

function formatTime(seconds: number) {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}

export default function OnboardingPage() {
  const { isLoaded, isSignedIn, getToken } = useAuth();
  const router = useRouter();
  const [started, setStarted] = useState(false);
  const [skipping, setSkipping] = useState(false);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const {
    session,
    loading,
    creating,
    error,
    message,
    setMessage,
    sending,
    aiBusy,
    liveTranscript,
    completing,
    timeLeft,
    inputMode,
    selectMode,
    isRecording,
    voice,
    canRetryVoice,
    pendingVoice,
    start,
    sendMessage,
    sendVoiceMessage,
    toggleRecording,
    completeConversation,
    clearStoredSession,
  } = usePracticeSession({
    timeLimitSeconds: FIRST_PRACTICE_TIME_LIMIT_SECONDS,
    storagePrefix: `${SESSION_KEY}:onboarding`,
    autoScenarioId: "first_practice",
    onCompleted: async (reportId) => {
      await markOnboardingComplete();
      router.push(`/reports/${encodeURIComponent(reportId)}`);
    },
  });

  async function markOnboardingComplete() {
    try {
      await authedFetch(getToken, "/auth/onboarding-complete", { method: "POST" });
    } catch {
      // Onboarding completion is best effort; never block the practice flow.
    }
  }

  useEffect(() => {
    if (isLoaded && !isSignedIn) router.replace("/sign-in");
  }, [isLoaded, isSignedIn, router]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [session?.turns]);

  const inPractice = started || Boolean(session);
  const canStart = !loading && !creating;

  async function startPractice() {
    if (!canStart) return;
    const ok = await start();
    if (ok) setStarted(true);
  }

  async function skipOnboarding() {
    if (skipping) return;
    setSkipping(true);
    await markOnboardingComplete();
    clearStoredSession();
    router.push("/");
  }

  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <header className="flex h-16 shrink-0 items-center justify-between border-b border-line bg-white px-6 md:px-12">
        <div className="relative h-16 w-[128px]">
          <Image src="/brand/delphi-logo.svg" alt="Delphi" fill priority className="object-contain object-left" />
        </div>
        <p className="text-[11px] font-bold tracking-[1.2px] text-muted">
          WELCOME TO YOUR FIRST PRACTICE
        </p>
      </header>

      <main className="flex flex-1 flex-col gap-6 px-6 pb-6 pt-8 md:px-12">
        {error && (
          <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700">
            {error}
          </div>
        )}

        {canRetryVoice && pendingVoice.current && (
          <button
            type="button"
            className="self-start text-[13px] font-bold text-forest underline"
            disabled={sending || isRecording || completing}
            onClick={() => { if (pendingVoice.current) void sendVoiceMessage(pendingVoice.current.blob); }}
          >
            Retry recorded message
          </button>
        )}

        <div className="flex flex-col gap-6 md:flex-row md:items-center md:justify-between">
          <div className="flex flex-col gap-2">
            <h1 className="font-display text-[30px] font-semibold leading-[1.4] text-ink">
              Let&apos;s start with you.
            </h1>
            <p className="text-[16px] leading-6 text-muted">
              Try a one-minute introduction. A small first step toward more confident conversations.
            </p>
          </div>
          <div
            className="flex w-full shrink-0 flex-col items-center gap-[5px] rounded-xl border border-line bg-mint px-5 py-4 md:w-[220px]"
            title="One-minute first practice"
          >
            <div className="flex w-full items-center justify-center gap-[14px]">
              <ClockIcon size={22} className="text-forest" />
              <span className="font-display text-[32px] font-semibold leading-none text-forest">
                {inPractice ? formatTime(timeLeft) : "1:00"}
              </span>
            </div>
            <span className="text-[11px] text-muted">
              {inPractice ? "Time remaining" : "Starts when you're ready"}
            </span>
          </div>
        </div>

        <div className="flex flex-1 flex-col items-start gap-8 lg:flex-row">
          <aside className="flex w-full shrink-0 flex-col gap-6 lg:w-[328px]">
            <div className="flex flex-col gap-4">
              <p className="text-[12px] font-bold tracking-[1.2px] text-muted">YOUR FIRST PRACTICE</p>
              <div className="flex items-center gap-[14px]">
                <div className="flex size-[62px] shrink-0 items-center justify-center rounded-full bg-line font-display text-[34px] font-semibold leading-none text-ink">
                  D
                </div>
                <div className="flex flex-col gap-[6px]">
                  <p className="text-[18px] font-medium leading-6 text-ink">Delphi</p>
                  <p className="text-[13px] text-muted">Your Delphi practice partner</p>
                </div>
              </div>
              <p className="text-[14px] leading-6 text-muted">
                A relaxed space to try Delphi. Take a moment to read the prompt and tips before you begin.
              </p>
            </div>

            <div className="flex flex-col gap-3 rounded-xl border border-line bg-mint px-6 pb-6 pt-5">
              <SparklesIcon size={24} className="text-forest" />
              <p className="text-[18px] font-bold leading-6 text-ink">Your one-minute prompt</p>
              <p className="text-[18px] font-medium leading-[26px] text-ink">{FIRST_PRACTICE_PROMPT}</p>
            </div>

            <div className="flex flex-col gap-[14px]">
              <p className="text-[17px] font-medium leading-6 text-ink">A few gentle pointers</p>
              <ul className="flex flex-col gap-[14px]">
                {GENTLE_POINTERS.map((pointer) => (
                  <li key={pointer} className="flex items-start gap-[10px]">
                    <CheckIcon size={18} className="mt-0.5 shrink-0 text-forest" />
                    <span className="text-[14px] leading-[22px] text-muted">{pointer}</span>
                  </li>
                ))}
              </ul>
            </div>
          </aside>

          <section className="relative flex min-h-[620px] w-full flex-1 flex-col overflow-hidden rounded-2xl border border-line bg-white">
            <div className="flex items-center gap-[14px] px-7 py-[26px]">
              <div className="flex size-[52px] shrink-0 items-center justify-center rounded-[26px] bg-line font-display text-[28px] font-semibold leading-none text-ink">
                D
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-[18px] font-medium leading-6 text-ink">Delphi</p>
                <div className="mt-[3px] flex items-center gap-[7px]">
                  <StatusDot className="text-forest" />
                  <span className="text-[12px] text-muted">Your Delphi practice partner</span>
                </div>
              </div>
              <span className="flex h-8 shrink-0 items-center justify-center rounded border border-line px-3 text-[10px] text-muted">
                1-minute practice
              </span>
            </div>

            <div className="h-px bg-line" />

            <div className="flex min-h-[320px] flex-1 flex-col gap-10 overflow-y-auto px-[30px] py-[30px]">
              <p className="text-center text-[12px] text-muted">
                A small moment to try something new. You&apos;ve got this.
              </p>

              {loading && (
                <>
                  <div className="h-16 rounded-xl bg-mint" />
                  <div className="h-24 rounded-xl bg-mint-deep" />
                </>
              )}

              {!loading && !session && (
                <div className="flex items-start gap-[14px]">
                  <div className="flex size-[35px] shrink-0 items-center justify-center rounded-[17px] bg-line font-display text-[19px] font-semibold text-ink">
                    D
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="mb-2 text-[12px] text-muted">Delphi</p>
                    <div className="rounded-br-[14px] rounded-tl-[14px] rounded-tr-[14px] bg-mint px-[22px] py-[17px] text-[16px] leading-[1.75] text-ink">
                      {FIRST_PRACTICE_PROMPT}
                    </div>
                  </div>
                </div>
              )}

              {session?.turns.map((turn) =>
                turn.speaker === "user" ? (
                  <div key={turn.id} className="flex justify-end">
                    <div className="max-w-[85%] rounded-2xl bg-forest px-5 py-3 text-[14px] leading-relaxed text-white">
                      {turn.content}
                    </div>
                  </div>
                ) : (
                  <div key={turn.id} className="flex items-start gap-[14px]">
                    <div className="flex size-[35px] shrink-0 items-center justify-center rounded-[17px] bg-line font-display text-[19px] font-semibold text-ink">
                      D
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="mb-2 text-[12px] text-muted">Delphi</p>
                      <div className="rounded-br-[14px] rounded-tl-[14px] rounded-tr-[14px] bg-mint px-[22px] py-[17px] text-[16px] leading-[1.75] text-ink">
                        {turn.content}
                      </div>
                    </div>
                  </div>
                )
              )}

              {(isRecording || sending) && liveTranscript && (
                <div className="flex justify-end">
                  <div className="max-w-[85%] rounded-2xl bg-forest px-5 py-3 text-[14px] italic leading-relaxed text-white">
                    {liveTranscript}
                    <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-white/60 align-middle" />
                  </div>
                </div>
              )}

              {(aiBusy || isRecording) && (
                <div className="flex justify-center py-2">
                  <span className="inline-flex items-center gap-2 text-[13px] text-muted">
                    <span className="flex gap-1">
                      <span className="size-1.5 animate-bounce rounded-full bg-muted" />
                      <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:150ms]" />
                      <span className="size-1.5 animate-bounce rounded-full bg-muted [animation-delay:300ms]" />
                    </span>
                    {isRecording ? "Listening…" : "Responding…"}
                  </span>
                </div>
              )}

              <div ref={chatEndRef} />
            </div>

            <div className="h-px bg-line" />

            <div className="flex flex-col gap-2 px-[26px] py-3">
              <div className="flex items-center gap-[14px]">
                <button
                  type="button"
                  onClick={() => selectMode("speak")}
                  className={`flex h-10 items-center gap-2 text-[14px] ${
                    inputMode === "speak" ? "font-medium text-forest" : "text-muted"
                  }`}
                >
                  <MicIcon size={20} />
                  Speak
                </button>
                <button
                  type="button"
                  onClick={() => selectMode("type")}
                  className={`flex h-10 items-center gap-2 rounded-[5px] px-3 text-[14px] ${
                    inputMode === "type" ? "bg-mint font-medium text-forest" : "text-muted"
                  }`}
                >
                  <KeyboardIcon size={20} />
                  Type
                </button>
                <p className="ml-auto text-right text-[10px] text-muted">No perfect words needed.</p>
              </div>

              {inputMode === "type" ? (
                <div className="flex h-16 items-center gap-[30px] rounded-[9px] border border-line pl-[18px] pr-[14px]">
                  <input
                    aria-label="Your response"
                    maxLength={8000}
                    value={message}
                    onChange={(e) => setMessage(e.target.value)}
                    onKeyDown={(e) => e.key === "Enter" && !e.shiftKey && sendMessage()}
                    placeholder={!session || timeLeft <= 0 ? "Press play to begin…" : "Type your response…"}
                    disabled={!session || sending || isRecording || voice.starting || completing || timeLeft <= 0}
                    className="min-w-0 flex-1 bg-transparent text-[14px] text-ink outline-none placeholder:text-muted disabled:opacity-50"
                  />
                  <button
                    type="button"
                    onClick={sendMessage}
                    aria-label="Send response"
                    disabled={!message.trim() || !session || sending || isRecording || voice.starting || completing || timeLeft <= 0}
                    className="flex h-11 w-[46px] shrink-0 items-center justify-center rounded-lg bg-forest text-[16px] font-bold text-white disabled:opacity-40"
                  >
                    ↑
                  </button>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={toggleRecording}
                  disabled={!session || sending || completing || voice.starting || timeLeft <= 0}
                  className={`flex h-16 items-center justify-center gap-2 rounded-lg border text-[14px] font-medium disabled:opacity-40 ${
                    isRecording
                      ? "animate-pulse border-red-200 bg-red-50 text-red-700"
                      : "border-line bg-mint text-forest"
                  }`}
                >
                  <MicIcon size={20} />
                  {isRecording ? "Stop recording" : "Start speaking"}
                </button>
              )}

              <div className="flex items-center gap-4">
                <button
                  type="button"
                  onClick={() => completeConversation()}
                  disabled={!session || completing || sending || isRecording || voice.starting || !session?.turns.some(t => t.speaker === "user")}
                  className="flex h-9 shrink-0 items-center justify-center rounded-md border border-forest px-[22px] text-[12px] font-bold text-forest disabled:opacity-40"
                >
                  {completing ? "Completing…" : "End conversation"}
                </button>
                <p className="ml-auto hidden text-right text-[11px] text-muted sm:block">
                  You can switch between typing and speaking at any time.
                </p>
              </div>
            </div>

            {!inPractice && (
              <div className="absolute inset-x-0 bottom-0 top-[105px] z-10 flex flex-col items-center justify-center gap-6 overflow-clip bg-[rgba(220,235,204,0.95)] px-6 text-center">
                <p className="text-[11px] font-bold tracking-[1.2px] text-forest">
                  ONE MINUTE. JUST FOR YOU.
                </p>
                <button
                  type="button"
                  onClick={startPractice}
                  disabled={!canStart}
                  aria-label="Start one-minute practice"
                  className="flex size-20 items-center justify-center rounded-full bg-forest text-white disabled:opacity-60"
                >
                  <PlayIcon size={26} />
                </button>
                <p className="font-display text-[28px] font-semibold leading-[1.5] text-forest">
                  Press when ready!
                </p>
                <div className="text-[16px] leading-[1.5] text-forest">
                  <p>Read the prompt and tips, then press play to begin.</p>
                  <p>Your 1-minute timer won&apos;t start until you do.</p>
                </div>
                <p className="text-[13px] text-muted">Speak or type. No perfect words needed.</p>
              </div>
            )}
          </section>
        </div>

        <div className="flex h-8 items-center">
          <button
            type="button"
            onClick={skipOnboarding}
            disabled={skipping}
            className="text-[13px] font-medium text-muted hover:text-forest disabled:opacity-50"
          >
            {skipping ? "Skipping…" : "Skip →"}
          </button>
        </div>
      </main>
    </div>
  );
}
