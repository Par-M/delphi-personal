import json
import logging

from app.feedback.schemas import FeedbackAnalysis

logger = logging.getLogger(__name__)


class FeedbackGenerator:
    def generate(
        self,
        analysis: dict,
        scenario_name: str,
        persona_name: str,
        rag_context: str = "",
        suggestions: dict | None = None,
        timed_out: bool = False,
        scenario_id: str = "",
    ) -> str:
        timed_out = timed_out or bool(analysis.get("timed_out"))
        score = analysis.get("overall_score", 0)
        strengths = analysis.get("strengths", [])
        weaknesses = analysis.get("weaknesses", [])
        goal = analysis.get("goal_completion", "unknown")

        recommendations = analysis.get("recommendations") or self._build_recommendations(analysis, timed_out=timed_out)
        suggested_responses = analysis.get("suggested_responses") or None
        if suggestions:
            if suggestions.get("recommendations"):
                recommendations = suggestions["recommendations"]
            if suggestions.get("suggested_responses"):
                suggested_responses = suggestions["suggested_responses"]

        report = {
            "scenario": scenario_name,
            "scenario_id": scenario_id,
            "persona": persona_name,
            "overall_score": score,
            "assessment_method": analysis.get("assessment_method", "legacy_heuristic"),
            "assessment_note": analysis.get("assessment_note", "Legacy heuristic feedback; not a validated assessment."),
            "timed_out": timed_out,
            "time_limit_seconds": analysis.get("time_limit_seconds")
            or (60 if scenario_id == "first_practice" else 300),
            "rubric_observations": analysis.get("rubric_observations", []),
            "summary": analysis.get("summary") or self._build_summary(score, goal, timed_out=timed_out),
            "metrics": {
                "confidence": analysis.get("confidence_score", 0),
                "clarity": analysis.get("clarity_score", 0),
                "filler_word_count": analysis.get("filler_word_count", 0),
                "filler_words": analysis.get("filler_words", []),
                "total_turns": analysis.get("total_turns", 0),
                "total_user_words": analysis.get("total_user_words", 0),
                "avg_response_length": analysis.get("avg_response_length", 0),
            },
            "goal_completion": goal,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "recommendations": recommendations,
        }

        if analysis.get("transcript_examples"):
            report["transcript_examples"] = analysis["transcript_examples"]

        if analysis.get("feedback_sections"):
            report["feedback_sections"] = analysis["feedback_sections"]

        if analysis.get("transcript"):
            report["transcript"] = analysis["transcript"]

        if analysis.get("profile"):
            report["profile"] = analysis["profile"]

        if rag_context:
            references = self._extract_references(rag_context)
            report["references"] = references

        if suggested_responses:
            report["suggested_responses"] = suggested_responses

        return json.dumps(report, indent=2)

    def _extract_references(self, rag_context: str) -> list[dict]:
        refs = []
        for block in rag_context.split("\n\n---\n\n"):
            lines = block.strip().split("\n")
            if not lines:
                continue
            source = "unknown"
            text = block
            for line in lines:
                if line.startswith("[Source:"):
                    source = line.replace("[Source:", "").replace("]", "").strip()
                    text = "\n".join(lines[1:])
            refs.append({"source": source, "snippet": text[:200]})
        return refs

    def _build_summary(self, score, goal: str, timed_out: bool = False) -> str:
        if timed_out:
            return "The 5-minute time limit expired before the conversation objective was completed. Review your transcript cues below to identify where pacing and concise communication can help you achieve your goals within the time window."
        return "Review the transcript observations below, then choose one skill to practice again. Goal achievement and communication quality require review in context."

    def _build_recommendations(self, analysis: dict, timed_out: bool = False) -> list[str]:
        recs: list[str] = []
        if timed_out or analysis.get("timed_out"):
            recs.append("Practice pacing: with a 5-minute time limit, aim to establish your key points early so you have time to address the scenario objective before time runs out.")

        examples = analysis.get("transcript_examples", []) or []
        for ex in examples[:2]:
            if not isinstance(ex, dict):
                continue
            quote = (ex.get("quote") or "").strip()
            label = (ex.get("label") or "your response").strip()
            if not quote:
                continue
            said = _short_quote(quote)
            recs.append(
                f"You said: \"{said}\". {_strategy_for_label(label)} Try saying: \"{_example_for_label(label, quote)}\""
            )

        for item in analysis.get("rubric_observations", []) or []:
            if not isinstance(item, dict) or item.get("observed"):
                continue
            criterion = str(item.get("criterion", "this skill")).strip()
            recs.append(
                f"No clear text cue was found for '{criterion}'. {_strategy_for_label(criterion)} "
                f"Try saying: \"{_example_for_label(criterion, '')}\""
            )
            if len(recs) >= 4:
                break

        if analysis.get("filler_word_count", 0) > 3:
            recs.append("Listen back for repeated filler sounds and consider a brief pause where it helps your meaning.")

        if not recs:
            recs.append("Pick one moment from your transcript and rewrite it with a clearer point, reason, and specific example.")
        recs.append("Practice again, focusing on one specific change rather than a numerical score.")

        seen = set()
        deduped = []
        for r in recs:
            k = r.strip().lower()
            if k and k not in seen:
                seen.add(k)
                deduped.append(r.strip())
        return deduped[:5]


def _short_quote(text: str, limit: int = 120) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def _strategy_for_label(label: str) -> str:
    l = (label or "").lower()
    if "introduction" in l:
        return "A clearer intro is often more effective: name, context, and one memorable detail."
    if "follow-up question" in l or "question" in l:
        return "A specific follow-up question can make the exchange more two-way and show active listening."
    if "next contact" in l or "next step" in l:
        return "Ending with a concrete next step makes it easier to keep momentum."
    if "result" in l:
        return "Adding a measurable result makes your impact clearer and more credible."
    if "action" in l:
        return "Describing your specific action helps the listener understand your contribution."
    if "promotion" in l:
        return "Framing the ask around evidence and impact can be more persuasive."
    if "learning" in l:
        return "Naming what you learned and what you'll change next shows growth."
    if "proposal" in l:
        return "A concrete proposal can move the conversation from tension to resolution."
    return "Being specific and concrete can make your message easier to follow."


def _example_for_label(label: str, said: str) -> str:
    l = (label or "").lower()
    if "introduction" in l:
        return "Hi, I'm [name]. I work on [role/team], and lately I've been focused on [one specific thing]."
    if "follow-up question" in l or "question" in l:
        return "That's interesting—what's the biggest challenge you're seeing with that right now?"
    if "next contact" in l or "next step" in l:
        return "I'd love to continue this—could we connect on LinkedIn or set up a quick 10-minute chat next week?"
    if "result" in l:
        return "I led that effort and it reduced turnaround time by 20% over two months."
    if "action" in l:
        return "I took ownership by mapping the plan, coordinating the team, and shipping the first version."
    if "promotion" in l:
        return "Based on results like [specific impact], I'd like to discuss what it would take to move into [next level]."
    if "learning" in l:
        return "One thing I learned was [lesson], so next time I'll [specific change]."
    if "proposal" in l:
        return "Would it work if we split ownership this way: [option A] for you and [option B] for me, then review in two weeks?"
    if said:
        return "My main point is [clear point], because [reason], and the outcome was [specific result]."
    return "My main point is [clear point], because [reason], and the outcome was [specific result]."
