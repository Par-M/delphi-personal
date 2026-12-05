"use client";

import { useEffect, useState } from "react";
import { useAuth } from "@clerk/nextjs";
import { useRouter } from "next/navigation";
import Link from "next/link";
import AuthGate from "@/components/AuthGate";
import ScenarioSymbol, { symbolForScenario } from "@/components/ScenarioSymbols";
import { authedFetch, SESSION_KEY, type Scenario } from "@/lib/api";

export default function ScenariosPage() {
  const { isSignedIn, getToken, userId } = useAuth();
  const router = useRouter();
  const [scenarios, setScenarios] = useState<Scenario[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [creatingId, setCreatingId] = useState<string | null>(null);

  useEffect(() => {
    if (!isSignedIn) return;
    authedFetch(getToken, "/conversations/scenarios")
      .then((data) => setScenarios(data as Scenario[]))
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [isSignedIn, getToken]);

  async function startConversation(scenario: Scenario) {
    setCreatingId(scenario.id);
    setError(null);
    try {
      const data = await authedFetch(getToken, "/conversations", {
        method: "POST",
        body: JSON.stringify({ scenario_id: scenario.id }),
      });
      localStorage.setItem(`${SESSION_KEY}:${userId}`, data.id);
      router.push("/conversation");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to start conversation");
      setCreatingId(null);
    }
  }

  return (
    <AuthGate surface="header" title="Practice">
      <main className="w-full bg-canvas px-6 py-8 lg:px-[176px] lg:py-8">
        <Link href="/" className="text-[13px] text-muted hover:text-forest">
          ← Back to home
        </Link>

        {error && (
          <div role="alert" className="mt-6 rounded-xl border border-red-200 bg-red-50 px-5 py-4 text-sm text-red-700">
            {error}
          </div>
        )}

        <section className="mt-8">
          <div className="mb-4 flex items-baseline justify-between gap-4">
            <h2 className="font-display text-[20px] font-semibold text-ink">
              Available practice scenarios
            </h2>
            <p className="text-[13px] text-muted">Real scenarios from your Delphi account</p>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {loading
              ? [0, 1, 2].map((i) => <ScenarioCardSkeleton key={i} />)
              : scenarios.map((scenario) => (
                  <ScenarioCard
                    key={scenario.id}
                    scenario={scenario}
                    starting={creatingId === scenario.id}
                    onStart={startConversation}
                  />
                ))}
          </div>
          {!loading && scenarios.length === 0 && !error && (
            <div className="mt-4 rounded-xl border border-line bg-white p-6 text-[13px] text-muted">
              No scenarios available — is the backend running?
            </div>
          )}
        </section>
      </main>
    </AuthGate>
  );
}

function ScenarioCard({
  scenario,
  starting,
  onStart,
}: {
  scenario: Scenario;
  starting: boolean;
  onStart: (scenario: Scenario) => void;
}) {
  return (
    <button
      type="button"
      onClick={() => onStart(scenario)}
      disabled={starting}
      className="flex min-h-[210px] flex-col gap-3 rounded-xl border border-line bg-white p-5 text-left transition-colors hover:border-forest disabled:opacity-60"
    >
      <div className="flex items-center justify-between">
        <ScenarioSymbol kind={symbolForScenario(scenario.id)} />
        <span className="text-[11px] capitalize text-muted">{scenario.difficulty}</span>
      </div>
      <span className="font-display text-[18px] font-semibold text-ink">{scenario.name}</span>
      <span className="text-[13px] leading-5 text-muted">{scenario.description}</span>
      <span className="mt-auto text-[13px] font-bold text-forest">
        {starting ? "Starting…" : "Start practice →"}
      </span>
    </button>
  );
}

function ScenarioCardSkeleton() {
  return (
    <div className="flex min-h-[210px] flex-col gap-3 rounded-xl border border-line bg-white p-5">
      <div className="size-[72px] rounded bg-mint" />
      <div className="h-4 w-2/3 rounded bg-mint" />
      <div className="h-3 w-full rounded bg-mint" />
      <div className="h-3 w-4/5 rounded bg-mint" />
      <div className="mt-auto h-3 w-28 rounded bg-mint-deep" />
    </div>
  );
}
