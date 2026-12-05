"""Detailed, transcript-grounded coaching for the first-practice introduction."""
import logging
import re

from app.conversations.gemini_client import GeminiClient, GroqClient
from app.core.settings import settings
from app.feedback.advisor import _extract_json_object, _short_quote

logger = logging.getLogger(__name__)

FIRST_PRACTICE_TIME_LIMIT_SECONDS = 60
FIRST_PRACTICE_PROMPT = "Introduce yourself and what are you looking to get out of Delphi?"

_NAME_RE = re.compile(
    r"\b(?:i'?m|i am|my name(?:'s| is)|this is)\s+"
    r"(?!looking|hoping|trying|here|a|an|the|not|really|just|from|in|on|at|so|"
    r"very|currently|working|studying|interested|excited|nervous|new|happy|glad|"
    r"good|also|still|always|usually|keen|eager|open|ready|based)\b"
    r"([a-z][a-z'\-]{1,30})\b",
    re.I,
)
_GOAL_RE = re.compile(
    r"\b(looking to|looking for|hope|hoping|want|would like|get out of|"
    r"get better|improve|confiden|practice|learn|help me|goal|support)\b",
    re.I,
)
_ROLE_RE = re.compile(
    r"\b(i work as|i work in|i'?m a|i am a|my role is|my job is|i'?m an|i am an)\b",
    re.I,
)
_SPECIFIC_RE = re.compile(
    r"\b(because|when|especially|lately|recently|at work|on my team|with my|"
    r"in meetings|last week|currently|right now|for example)\b",
    re.I,
)
_SITUATION_RE = re.compile(
    r"\b(networking|small talk|introduc\w*|cold outreach|follow[- ]?up|asking for help|"
    r"raise|promotion|negotiat\w*|mentor\w*|disagree\w*|feedback|conflict|"
    r"saying no|speaking up|meetings?|presentation\w*)\b",
    re.I,
)

_BLACKLIST_NAMES = {
    "looking", "hoping", "trying", "here", "a", "an", "the", "not", "really",
    "just", "from", "in", "on", "at", "so", "very", "currently", "working",
    "studying", "interested", "excited", "nervous", "new", "happy", "glad",
    "good", "also", "still", "always", "usually", "keen", "eager", "open",
    "ready", "based",
}


class FirstPracticeCoach:
    """Turns a first-practice transcript into specific, useful feedback.

    The optional LLM path is grounded in the actual transcript. When no provider
    is configured, the deterministic fallback still quotes the user and points
    at concrete gaps instead of emitting a generic template.
    """

    def __init__(self, ai_service=None):
        self.ai_service = ai_service

    def review(
        self,
        user_turns: list[str],
        ai_turns: list[str],
        profile: dict | None = None,
        timed_out: bool = False,
    ) -> dict:
        user_turns = [turn.strip() for turn in user_turns if turn and turn.strip()]
        if not user_turns:
            return self._empty_review(timed_out)

        ai = self._get_ai_service()
        if ai is not None:
            try:
                reviewed = self._review_with_llm(user_turns, ai_turns, profile, ai)
                if reviewed:
                    return reviewed
            except Exception as exc:
                logger.warning("First-practice coach LLM failed; using fallback: %s", exc)

        return self._fallback_review(user_turns, profile, timed_out)

    def _get_ai_service(self):
        if self.ai_service is not None:
            return self.ai_service
        if settings.GROQ_API_KEY:
            self.ai_service = GroqClient()
        elif settings.GEMINI_API_KEY:
            self.ai_service = GeminiClient()
        return self.ai_service

    def _review_with_llm(
        self,
        user_turns: list[str],
        ai_turns: list[str],
        profile: dict | None,
        ai,
    ) -> dict | None:
        transcript_lines = []
        for index, turn in enumerate(user_turns):
            transcript_lines.append(f"User: {turn}")
            if index < len(ai_turns):
                transcript_lines.append(f"Delphi: {ai_turns[index]}")
        transcript = "\n".join(transcript_lines)

        role = _resolved_role(profile)
        situations = _profile_situations(profile)
        profile_block = []
        if role:
            profile_block.append(f"- Role selected during onboarding: {role}")
        if situations:
            profile_block.append(f"- Situations selected during onboarding: {', '.join(situations)}")

        prompt = f"""You are Delphi's communication coach. A new user just completed a one-minute first practice.

The prompt they were given was: "{FIRST_PRACTICE_PROMPT}"

Transcript:
{transcript}

What we know from onboarding:
{chr(10).join(profile_block) or "- No onboarding details were provided."}

Write feedback that is genuinely about THIS transcript. Quote the user's exact words. Do not invent details, feelings, or experiences. Do not give a numerical score. Be warm, direct, and specific. If something is missing, say what is missing and show how to add it.

Return only a JSON object with exactly these keys:
{{
  "overall_score": 0,
  "summary": "3-5 sentences that describe how the introduction landed and what would make it stronger.",
  "goal_completion": "one short line, e.g. Introduced themselves and named a goal.",
  "strengths": ["specific things the user actually did well, each tied to a quote or detail"],
  "weaknesses": ["specific gaps in the introduction, each explained without judgement"],
  "recommendations": ["concrete next actions that quote or paraphrase the user and show a better option"],
  "suggested_responses": [{{"weakness": "the gap this fixes", "response": "a complete, natural introduction the user could say next time"}}],
  "transcript_examples": [{{"type": "strength" or "weakness", "label": "short label", "quote": "exact user words"}}],
  "sections": [{{"heading": "short heading", "body": "a detailed paragraph"}}]
}}

Rules:
- Use 4-6 sections. Cover: what they said, how it landed, what worked, what to sharpen, a stronger version, and what to practice next.
- Every strength and gap must be supported by the transcript or by an explicitly missing element. Never praise generic qualities.
- The rewritten introduction must reuse the user's real details where they exist and use clear placeholders only where a detail is genuinely absent.
- overall_score must be an integer 0-100 based only on observable elements in this introduction: name (20), role/context (20), clear goal (20), specific situation (20), concrete detail/length (10), and engagement across turns (10). Do not score confidence, voice, or anything not in the transcript.
- Keep the JSON valid. No markdown fences."""
        raw = ai.generate(prompt)
        data = _extract_json_object(raw)
        if not data:
            return None
        return self._normalize_llm_review(data, user_turns, profile)

    def _normalize_llm_review(self, data: dict, user_turns: list[str], profile: dict | None) -> dict | None:
        summary = _clean_text(data.get("summary"))
        sections = _clean_sections(data.get("sections"))
        if not summary and not sections:
            return None

        strengths = _string_list(data.get("strengths"))
        weaknesses = _string_list(data.get("weaknesses"))
        recommendations = _string_list(data.get("recommendations"))
        suggested = _clean_suggested_responses(data.get("suggested_responses"))
        examples = _clean_examples(data.get("transcript_examples"), user_turns)

        if not summary:
            summary = " ".join(sections[0]["body"].split()[:4]) if sections else ""

        if not sections:
            sections = self._fallback_sections(
                user_turns, profile, strengths, weaknesses, suggested
            )

        score = _clamp_score(data.get("overall_score"), self._fallback_score(user_turns, profile))

        return {
            "overall_score": score,
            "summary": summary,
            "goal_completion": _clean_text(data.get("goal_completion")) or _goal_status(user_turns, profile),
            "strengths": strengths,
            "weaknesses": weaknesses,
            "recommendations": recommendations,
            "suggested_responses": suggested,
            "transcript_examples": examples,
            "feedback_sections": sections,
            "assessment_method": "first_practice_coach_v1",
            "assessment_note": "Transcript-based coach review. The score reflects observable elements in this introduction (name, role, goal, specific situation, detail), not voice or confidence.",
            "time_limit_seconds": FIRST_PRACTICE_TIME_LIMIT_SECONDS,
        }

    def _empty_review(self, timed_out: bool) -> dict:
        return {
            "overall_score": 0,
            "summary": (
                "The practice ended before you sent a response, so there is no introduction "
                "to review yet. The next step is simply to say who you are, what you do, and "
                "one situation you would like to feel more confident in."
            ),
            "goal_completion": "No introduction recorded",
            "strengths": [],
            "weaknesses": ["No user response was recorded before the session ended."],
            "recommendations": [
                'Try opening with: "Hi, I\'m [your name]. My role is [your role]. '
                'I\'d like to get better at [one specific situation], and I\'m hoping Delphi can help me practice it."'
            ],
            "suggested_responses": [
                {
                    "weakness": "No introduction recorded",
                    "response": "Hi, I'm [your name]. My role is [your role]. I'd like to get better at [one specific situation], and I'm hoping Delphi can help me practice it.",
                }
            ],
            "transcript_examples": [],
            "feedback_sections": [
                {
                    "heading": "What happened",
                    "body": (
                        "This session ended without a user response. That can happen if the timer "
                        "ran out or the page was closed. There is nothing to critique in the transcript, "
                        "so the most useful next step is to try again and send one honest sentence."
                    ),
                },
                {
                    "heading": "What to practice next",
                    "body": (
                        "Keep it small: your name, your role or context, and one real situation "
                        "you want to handle better. You do not need a polished answer for a first practice."
                    ),
                },
            ],
            "assessment_method": "first_practice_coach_fallback_v1",
            "assessment_note": "No user response was recorded, so this review only explains the next step.",
            "time_limit_seconds": FIRST_PRACTICE_TIME_LIMIT_SECONDS,
            "timed_out": timed_out,
        }

    def _fallback_review(self, user_turns: list[str], profile: dict | None, timed_out: bool) -> dict:
        first = user_turns[0]
        joined = " ".join(user_turns)
        name = _detect_name(first)
        role = _resolved_role(profile)
        role_mentioned = bool(_ROLE_RE.search(joined))
        goal_mentioned = bool(_GOAL_RE.search(joined))
        specific = bool(_SPECIFIC_RE.search(joined))
        mentioned_situations = _mentioned_situations(joined, profile)
        word_count = len(joined.split())

        strengths = []
        if name:
            strengths.append(
                f"You opened with your name ({name}), which gives Delphi a clear way to address you."
            )
        if role:
            strengths.append(
                f"You mentioned your role as {role}, so Delphi can connect the practice to your world."
            )
        elif role_mentioned:
            strengths.append(
                "You gave some context about your work, which helps Delphi make the conversation relevant."
            )
        if goal_mentioned:
            strengths.append(
                "You named what you want from Delphi instead of stopping at hello, so the conversation has a purpose."
            )
        if mentioned_situations:
            strengths.append(
                f"You connected your goal to a specific situation ({_join_list_mid_sentence(mentioned_situations)}), which makes the practice concrete."
            )
        if specific:
            strengths.append(
                "You included concrete context — a time, place, or example — which makes your introduction feel grounded."
            )
        if len(user_turns) >= 2:
            strengths.append(
                f"You stayed in the conversation for {len(user_turns)} turns, giving Delphi more to respond to."
            )
        if not strengths:
            strengths.append(
                "You took the first step and opened the conversation, which is the hardest part of a first practice."
            )

        weaknesses = []
        if not name:
            weaknesses.append(
                "Your opening did not include your name, so the introduction felt less personal and Delphi had no anchor for addressing you."
            )
        if not role and not role_mentioned:
            weaknesses.append(
                "There was little context about your role or background, so Delphi had to guess what your work is like."
            )
        if not goal_mentioned:
            weaknesses.append(
                "You did not say what you are hoping to get out of Delphi, so the conversation lacked a clear direction."
            )
        if not mentioned_situations:
            if _profile_situations(profile):
                weaknesses.append(
                    "You kept the goal broad. Naming one of the situations you selected — "
                    f"{_join_list_mid_sentence(_profile_situations(profile)[:2])} — would make the practice more useful."
                )
            else:
                weaknesses.append(
                    "Your goal stayed broad. Naming one specific situation would make the practice more useful."
                )
        if word_count < 25:
            weaknesses.append(
                f"Your introduction was brief ({word_count} words), so there was not much detail for Delphi to work with."
            )
        if len(user_turns) == 1:
            weaknesses.append(
                "The conversation ended after one turn, so there was no chance to build on the introduction or ask a follow-up."
            )

        rewritten = _build_rewritten_intro(name, role, mentioned_situations or _profile_situations(profile))
        goal_status = _goal_status(user_turns, profile)

        summary = _fallback_summary(
            name, role or ("your work" if role_mentioned else ""), goal_mentioned,
            mentioned_situations, word_count, len(user_turns),
        )

        recommendations = _build_recommendations(first, name, role, goal_mentioned, mentioned_situations, profile, word_count)
        suggested = [{"weakness": "Make the introduction complete", "response": rewritten}]

        examples = [
            {
                "type": "strength" if (name or goal_mentioned) else "weakness",
                "label": "Your opening",
                "quote": first,
            }
        ]
        if len(user_turns) > 1:
            examples.append({
                "type": "strength",
                "label": "Follow-up turn",
                "quote": user_turns[-1],
            })

        sections = self._fallback_sections(
            user_turns, profile, strengths, weaknesses, suggested, rewritten, summary
        )

        score = _fallback_score(user_turns, profile)

        return {
            "overall_score": score,
            "summary": summary,
            "goal_completion": goal_status,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "recommendations": recommendations,
            "suggested_responses": suggested,
            "transcript_examples": examples,
            "feedback_sections": sections,
            "assessment_method": "first_practice_coach_fallback_v1",
            "assessment_note": "Transcript-based coach review. The score reflects observable elements in this introduction (name, role, goal, specific situation, detail), not voice or confidence.",
            "time_limit_seconds": FIRST_PRACTICE_TIME_LIMIT_SECONDS,
            "timed_out": timed_out,
        }

    def _fallback_sections(
        self,
        user_turns: list[str],
        profile: dict | None,
        strengths: list[str],
        weaknesses: list[str],
        suggested: list[dict],
        rewritten: str | None = None,
        summary: str | None = None,
    ) -> list[dict]:
        first = user_turns[0]
        rewritten = rewritten or (suggested[0].get("response", "") if suggested else "")
        summary = summary or _fallback_summary(
            _detect_name(first), _resolved_role(profile), bool(_GOAL_RE.search(" ".join(user_turns))),
            _mentioned_situations(" ".join(user_turns), profile), len(" ".join(user_turns).split()),
            len(user_turns),
        )
        return [
            {"heading": "What you said", "body": f"You opened with: \u201c{_short_quote(first, 320)}\u201d"},
            {"heading": "How it landed", "body": summary},
            {"heading": "What worked", "body": " ".join(strengths)},
            {"heading": "What to sharpen", "body": " ".join(weaknesses) or "There was no major gap in this introduction; the next step is to make it even more specific."},
            {"heading": "A stronger version", "body": f"Try saying: \u201c{rewritten}\u201d"},
            {
                "heading": "What to practice next",
                "body": (
                    "In your next conversation, add one concrete detail: the situation, the person, "
                    "or the moment you want to handle better. Specificity gives Delphi something real to coach."
                ),
            },
        ]




def _clean_text(value) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _string_list(value) -> list[str]:
    if not isinstance(value, list):
        return []
    return [_clean_text(item) for item in value if _clean_text(item)]


def _clean_sections(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    sections = []
    for item in value:
        if not isinstance(item, dict):
            continue
        heading = _clean_text(item.get("heading"))
        body = _clean_text(item.get("body"))
        if heading and body:
            sections.append({"heading": heading, "body": body})
    return sections


def _clean_suggested_responses(value) -> list[dict]:
    if not isinstance(value, list):
        return []
    responses = []
    for item in value:
        if not isinstance(item, dict):
            continue
        response = _clean_text(item.get("response"))
        if response:
            responses.append({
                "weakness": _clean_text(item.get("weakness")),
                "response": response,
            })
    return responses


def _clean_examples(value, user_turns: list[str]) -> list[dict]:
    if not isinstance(value, list):
        return []
    joined = " ".join(user_turns)
    examples = []
    for item in value:
        if not isinstance(item, dict):
            continue
        quote = _clean_text(item.get("quote"))
        if quote and quote in joined:
            examples.append({
                "type": "strength" if item.get("type") == "strength" else "weakness",
                "label": _clean_text(item.get("label")) or "Transcript excerpt",
                "quote": quote,
            })
    return examples


def _resolved_role(profile: dict | None) -> str:
    if not profile:
        return ""
    role = _clean_text(profile.get("role"))
    other = _clean_text(profile.get("other_role"))
    if role == "Other" and other:
        return other
    return role


def _profile_situations(profile: dict | None) -> list[str]:
    if not profile:
        return []
    situations = profile.get("situations")
    if not isinstance(situations, list):
        return []
    return [_clean_text(item) for item in situations if _clean_text(item)]


def _detect_name(text: str) -> str:
    match = _NAME_RE.search(text)
    if not match:
        return ""
    candidate = match.group(1)
    if candidate.lower() in _BLACKLIST_NAMES:
        return ""
    return candidate


def _mentioned_situations(text: str, profile: dict | None) -> list[str]:
    mentioned = []
    lower = text.lower()
    for situation in _profile_situations(profile):
        if situation.lower() in lower:
            mentioned.append(situation)
    seen = {item.lower() for item in mentioned}
    for match in _SITUATION_RE.finditer(text):
        value = match.group(0)
        key = value.lower()
        # Skip a broad cue that is already covered by a more specific match,
        # e.g. "feedback" inside "Giving feedback".
        if any(key in existing or existing in key for existing in seen):
            continue
        mentioned.append(value)
        seen.add(key)
    return mentioned[:4]


def _join_list(values: list[str]) -> str:
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return f"{', '.join(values[:-1])}, and {values[-1]}"


def _lower_first(value: str) -> str:
    if not value:
        return value
    if value[:1].isupper() and not value.isupper():
        return value[:1].lower() + value[1:]
    return value


def _join_list_mid_sentence(values: list[str]) -> str:
    return _join_list([_lower_first(value) for value in values])


def _build_rewritten_intro(name: str, role: str, situations: list[str]) -> str:
    name_part = name or "[your name]"
    role_part = role or "[your role]"
    if situations:
        situation_part = _join_list_mid_sentence(situations[:2])
    else:
        situation_part = "[one situation you want to handle better]"
    return (
        f"Hi, I'm {name_part}. My role is {role_part}. "
        f"I'd like to get better at {situation_part}, and I'm hoping Delphi can help me "
        "practice those conversations so I feel more confident."
    )


def _goal_status(user_turns: list[str], profile: dict | None) -> str:
    joined = " ".join(user_turns)
    has_goal = bool(_GOAL_RE.search(joined))
    has_name = bool(_detect_name(user_turns[0])) if user_turns else False
    situations = _mentioned_situations(joined, profile) or _profile_situations(profile)
    if has_name and has_goal and situations:
        return "Introduced themselves, named a role, and connected the goal to a specific situation"
    if has_name and has_goal:
        return "Introduced themselves and named a goal"
    if has_goal:
        return "Shared a goal, but the introduction was still incomplete"
    return "Started the conversation, but did not fully introduce themselves"


def _fallback_summary(
    name: str,
    role: str,
    goal_mentioned: bool,
    situations: list[str],
    word_count: int,
    turn_count: int,
) -> str:
    parts = []
    if name:
        parts.append(f"You gave Delphi your name ({name}), which makes the opening personal.")
    else:
        parts.append("You opened the conversation, but did not give your name.")
    if role:
        parts.append(f"You added useful context by naming your role ({role}).")
    else:
        parts.append("You did not give much context about your role or background.")
    if goal_mentioned and situations:
        parts.append(
            f"You named a goal and tied it to {_join_list_mid_sentence(situations[:2])}, which gives the practice a concrete focus."
        )
    elif goal_mentioned:
        parts.append("You said what you want from Delphi, but the goal stayed broad rather than naming a specific situation.")
    else:
        parts.append("You did not say what you are hoping to get out of Delphi, so the conversation had no clear direction.")
    if word_count < 25:
        parts.append("The introduction was short, so a little more detail would give Delphi more to respond to.")
    if turn_count <= 1:
        parts.append("The conversation ended after one turn, so there was no chance to build on the opening.")
    parts.append(
        "A stronger introduction would include your name, your role, one specific situation, and what you hope Delphi helps you practice."
    )
    return " ".join(parts)



def _clamp_score(value, fallback: int) -> int:
    try:
        score = int(round(float(value)))
    except Exception:
        return fallback
    return max(0, min(100, score))


def _fallback_score(user_turns: list[str], profile: dict | None) -> int:
    if not user_turns:
        return 0
    joined = " ".join(user_turns)
    first = user_turns[0]
    score = 0
    if _detect_name(first):
        score += 20
    if _ROLE_RE.search(joined):
        score += 20
    if _GOAL_RE.search(joined):
        score += 20
    if _mentioned_situations(joined, profile):
        score += 20
    word_count = len(joined.split())
    if word_count >= 25 or _SPECIFIC_RE.search(joined):
        score += 10
    if len(user_turns) >= 2 or word_count >= 45:
        score += 10
    return max(0, min(100, score))

def _build_recommendations(
    first_turn: str,
    name: str,
    role: str,
    goal_mentioned: bool,
    situations: list[str],
    profile: dict | None,
    word_count: int,
) -> list[str]:
    quote = _short_quote(first_turn)
    recommendations = []

    if not name:
        recommendations.append(
            f"You said: \u201c{quote}\u201d. Adding your name gives the listener an immediate anchor. "
            f"Try: \u201cHi, I'm [your name] \u2014 {quote.lower()}\u201d."
        )
    if not role:
        recommendations.append(
            f"You said: \u201c{quote}\u201d. One sentence about your role or context would help Delphi tailor examples. "
            "Try: \u201cI work as [your role], where I [one thing you do].\u201d"
        )
    if not goal_mentioned:
        recommendations.append(
            f"You said: \u201c{quote}\u201d. Saying what you want from Delphi gives the conversation a purpose. "
            "Try: \u201cI'm hoping to get better at [specific situation].\u201d"
        )
    if not situations:
        selected = _profile_situations(profile)
        if selected:
            recommendations.append(
                f"You selected {_join_list_mid_sentence(selected[:2])} during onboarding, but did not mention a specific situation in the transcript. "
                f"Try adding: \u201cI'd especially like to feel more confident with {selected[0].lower()}.\u201d"
            )
        else:
            recommendations.append(
                "Add one concrete situation so the practice has a target. "
                "Try: \u201cI'd like to get better at speaking up when I disagree with a decision.\u201d"
            )
    if word_count < 25:
        recommendations.append(
            "Aim for two or three sentences next time: who you are, one situation you want to handle better, and what you hope Delphi helps you practice."
        )

    return recommendations[:5]
