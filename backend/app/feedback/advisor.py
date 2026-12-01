import json
import logging
import re

from app.conversations.gemini_client import GeminiClient, GroqClient
from app.conversations.scenarios import get_scenario
from app.core.settings import settings
from app.feedback.rag import RAGService

logger = logging.getLogger(__name__)

_tips_cache: dict[str, list[str]] = {}


def _parse_rag_context(rag_context: str) -> list[dict]:
    chunks = []
    for block in rag_context.split("\n\n---\n\n"):
        lines = block.strip().split("\n")
        if not lines:
            continue
        source = "unknown"
        text_lines = []
        for line in lines:
            if line.startswith("[Source:"):
                source = line.replace("[Source:", "").replace("]", "").strip()
            else:
                text_lines.append(line)
        text = " ".join(text_lines).strip()
        if text:
            chunks.append({"source": source, "text": text})
    return chunks


class ResearchAdvisor:
    def __init__(self, ai_service=None, rag: RAGService | None = None):
        self.ai_service = ai_service
        self.rag = rag or RAGService()

    def _get_ai_service(self):
        if self.ai_service is not None:
            return self.ai_service
        if settings.GROQ_API_KEY:
            self.ai_service = GroqClient()
        elif settings.GEMINI_API_KEY:
            self.ai_service = GeminiClient()
        return self.ai_service

    def suggest(self, scenario: dict, analysis: dict, rag_context: str, user_turns: list[str] | None = None) -> dict | None:
        chunks = _parse_rag_context(rag_context)
        if not chunks:
            return None

        ai = self._get_ai_service()
        if ai is not None:
            try:
                result = self._suggest_with_llm(scenario, analysis, chunks, ai, user_turns=user_turns)
                if result:
                    return result
            except Exception as e:
                logger.warning("LLM suggestions failed, using extractive fallback: %s", e)

        return self._suggest_extractive(analysis, chunks, user_turns=user_turns)

    def scenario_tips(self, scenario_id: str, top_k: int = 4) -> list[str] | None:
        cached = _tips_cache.get(scenario_id)
        if cached:
            return list(cached)

        scenario = get_scenario(scenario_id)
        if not scenario:
            return None
        query = f"{scenario.get('name', '')} {scenario.get('goal', '')} {scenario.get('context', '')}"
        chunks = self.rag.retrieve_chunks(query, top_k=top_k * 2, scenario_id=scenario_id)
        if not chunks:
            return None

        ai = self._get_ai_service()
        if ai is not None:
            try:
                tips = self._tips_with_llm(scenario, chunks, ai, top_k)
                if tips:
                    _tips_cache[scenario_id] = list(tips)
                    return tips
            except Exception as e:
                logger.warning("LLM tips failed, using extractive fallback: %s", e)

        tips = self._tips_extractive(chunks, top_k)
        if tips:
            _tips_cache[scenario_id] = list(tips)
        return tips

    def _suggest_with_llm(self, scenario: dict, analysis: dict, chunks: list[dict], ai, user_turns: list[str] | None = None) -> dict | None:
        weaknesses = analysis.get("weaknesses", []) or []
        strengths = analysis.get("strengths", []) or []
        excerpts = "\n\n".join(f"[Source: {c['source']}]\n{c['text']}" for c in chunks)
        transcript_snippet = ""
        if user_turns:
            joined = "\n".join([t.strip() for t in user_turns if t and t.strip()])
            transcript_snippet = joined[-1200:] if joined else ""

        prompt = f"""You are a communication coach grounded in research. A user practiced the "{scenario.get('name')}" scenario.

Transcript observations: {json.dumps(analysis.get("rubric_observations", []))}
These text cues do not establish confidence, quality, or goal achievement. Do not invent weaknesses.

Detected weaknesses: {', '.join(weaknesses) or 'none'}
Detected strengths: {', '.join(strengths) or 'none'}

User transcript (recent):
{transcript_snippet or "(none)"}

Research excerpts:
{excerpts}

Using ONLY the research excerpts, produce actionable feedback as JSON with exactly this shape:
{{
  "recommendations": [
    "You said: \"...\". A more effective approach is to ... Try saying: \"...\""
  ],
  "suggested_responses": [{{"weakness": "...", "response": "Say this instead: \\"...\\""}}]
}}

Rules:
- Make feedback concrete and specific. When possible, quote or closely paraphrase something the user said in the transcript and explain what to do differently.
- recommendations: each must be grounded in the excerpts. Prefer phrasing: "You said: \"X\" but [strategy from research] can be more effective. Try: \"Z\"." (adapt if X is not directly quotable).
- suggested_responses.response should be a concrete sentence/phrase the user can say next time (include it as the example to say).
- Do not cite sources. Return only the JSON object."""
        raw = ai.generate(prompt)
        data = _extract_json_object(raw)
        if not data:
            return None
        suggested = []
        for resp in data.get("suggested_responses", []) or []:
            if not isinstance(resp, dict):
                continue
            suggested.append({
                "weakness": resp.get("weakness", ""),
                "response": resp.get("response", ""),
            })
        return {
            "recommendations": data.get("recommendations", []) or [],
            "suggested_responses": [s for s in suggested if s["response"]],
        }

    def _suggest_extractive(self, analysis: dict, chunks: list[dict], user_turns: list[str] | None = None) -> dict | None:
        weaknesses = analysis.get("weaknesses", []) or []
        observations = analysis.get("rubric_observations", []) or []
        examples = analysis.get("transcript_examples", []) or []
        recommendations: list[str] = []
        suggested_responses: list[dict] = []

        # Prefer concrete "you said X -> try Z" using observed transcript quotes.
        quoted = [e for e in examples if isinstance(e, dict) and e.get("quote")]
        for i, ex in enumerate(quoted[:2]):
            said = str(ex.get("quote", "")).strip()
            label = str(ex.get("label", "your response")).strip()
            chunk = chunks[i % len(chunks)] if chunks else None
            snippet = _first_sentences(chunk["text"], 1) if chunk else ""
            if said:
                rec = f"You said: \"{_short_quote(said)}\". {_concrete_tip(label, snippet)}"
                recommendations.append(rec)
                suggested_responses.append({
                    "weakness": label,
                    "response": _example_rewrite(label, said),
                })

        # Fill remaining slots with research-grounded, concrete suggestions.
        for i, chunk in enumerate(chunks[:4]):
            if len(recommendations) >= 4:
                break
            snippet = _first_sentences(chunk["text"], 2)
            if not snippet:
                continue
            target = weaknesses[i % len(weaknesses)] if weaknesses else _missing_observation(observations, i)
            said = _pick_user_quote(user_turns, i)
            if said:
                recommendations.append(
                    f"You said: \"{_short_quote(said)}\". A more effective approach: {snippet} Try saying: \"{_example_rewrite(target, said)}\""
                )
            else:
                recommendations.append(f"Try this: {snippet}")
            suggested_responses.append({
                "weakness": target or "communication",
                "response": _example_rewrite(target, said),
            })

        # Deduplicate while preserving order.
        seen = set()
        deduped_recs = []
        for r in recommendations:
            k = r.strip().lower()
            if k and k not in seen:
                seen.add(k)
                deduped_recs.append(r.strip())

        if not deduped_recs:
            return None
        return {
            "recommendations": deduped_recs[:5],
            "suggested_responses": [s for s in suggested_responses if s.get("response")][:4],
        }

    def _tips_with_llm(self, scenario: dict, chunks: list[dict], ai, top_k: int) -> list[str] | None:
        excerpts = "\n\n".join(f"[Source: {c['source']}]\n{c['text']}" for c in chunks)
        prompt = f"""You are a communication coach. Using ONLY the research excerpts below, write {top_k} concise, actionable tips to succeed in this scenario.

Scenario: {scenario.get('name')}
Goal: {scenario.get('goal')}
Situation: {scenario.get('context')}

Research excerpts:
{excerpts}

Return only a JSON array of {top_k} strings, each a short actionable tip grounded in the excerpts."""
        raw = ai.generate(prompt)
        data = _extract_json_array(raw)
        if not data:
            return None
        tips = [str(t).strip() for t in data if str(t).strip()]
        return tips[:top_k] or None

    def _tips_extractive(self, chunks: list[dict], top_k: int) -> list[str]:
        tips = []
        for chunk in chunks[:top_k]:
            snippet = _first_sentences(chunk["text"], 1)
            if snippet:
                tips.append(snippet)
        return tips or None


def _extract_json_object(raw: str) -> dict | None:
    try:
        cleaned = _strip_code_fences(raw)
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end <= start:
            return None
        data = json.loads(cleaned[start:end + 1])
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _extract_json_array(raw: str) -> list | None:
    try:
        cleaned = _strip_code_fences(raw)
        start = cleaned.find("[")
        end = cleaned.rfind("]")
        if start == -1 or end <= start:
            return None
        data = json.loads(cleaned[start:end + 1])
        return data if isinstance(data, list) else None
    except Exception:
        return None


def _strip_code_fences(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _first_sentences(text: str, count: int) -> str:
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    keep = []
    for p in parts:
        p = p.strip()
        if p:
            keep.append(p)
        if len(keep) >= count:
            break
    return " ".join(keep)[:300]


def _short_quote(text: str, limit: int = 120) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _pick_user_quote(user_turns: list[str] | None, index: int) -> str:
    if not user_turns:
        return ""
    turns = [t.strip() for t in user_turns if t and t.strip()]
    if not turns:
        return ""
    # Prefer later turns where issues often appear, but stay deterministic.
    pick = turns[-1 - (index % min(len(turns), 3))]
    return pick


def _missing_observation(observations: list[dict], index: int) -> str:
    missing = [o.get("criterion", "") for o in observations if isinstance(o, dict) and not o.get("observed")]
    if missing:
        return str(missing[index % len(missing)])
    return "communication"


def _concrete_tip(label: str, research_snippet: str) -> str:
    label_l = (label or "").lower()
    if "introduction" in label_l:
        tip = "Lead with a clear 10-15 second intro: name, role/context, and one memorable detail."
    elif "follow-up question" in label_l or "question" in label_l:
        tip = "Ask one specific follow-up question to show you're listening and keep the conversation two-way."
    elif "next contact" in label_l or "next step" in label_l:
        tip = "Close with a concrete next step, like suggesting a follow-up time or exchanging contact info."
    elif "result" in label_l:
        tip = "Add a measurable result so the listener understands the impact of what you did."
    elif "action" in label_l:
        tip = "Describe the specific action you took so your contribution is clear."
    else:
        tip = "Be specific and concrete so the listener can easily follow your point."
    if research_snippet:
        return f"{tip} {research_snippet} Try a tighter version next time."
    return f"{tip} Try a tighter version next time."


def _example_rewrite(label: str, said: str) -> str:
    label_l = (label or "").lower()
    said_l = (said or "").lower()
    if "introduction" in label_l:
        return "Hi, I'm [name]. I work on [role/team], and recently I've been focused on [one specific thing]."
    if "follow-up question" in label_l or "question" in label_l:
        return "That's interesting—what's been the biggest challenge for you with that lately?"
    if "next contact" in label_l or "next step" in label_l:
        return "I'd love to continue this—can we connect on LinkedIn or set up a quick 10-minute chat next week?"
    if "result" in label_l:
        return "I led the change and it reduced turnaround time by 20% over two months."
    if "action" in label_l:
        return "I took ownership by organizing the plan, coordinating the team, and shipping the first version."
    if "promotion" in label_l:
        return "Based on the results I've delivered, like [specific impact], I'd like to discuss what it would take for me to move to [next level]."
    if "learning" in label_l:
        return "One thing I learned was [lesson], so next time I'll [specific change]."
    # Generic but concrete fallback, lightly informed by what they said.
    if said_l:
        return "Here's a clearer way to say it: [main point] because [reason], and the result was [specific outcome]."
    return "Here's a clearer way to say it: [main point] because [reason], and the result was [specific outcome]."
