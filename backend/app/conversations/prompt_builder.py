from app.conversations.context_manager import ContextManager
from app.conversations.scenarios import get_scenario


class PromptBuilder:
    def build(
        self,
        scenario_id: str,
        context_manager: ContextManager,
        onboarding_profile: dict | None = None,
    ) -> str:
        scenario = get_scenario(scenario_id)
        if not scenario:
            return ""

        persona = scenario["persona"]
        transcript = context_manager.get_transcript()

        parts = [
            f"You are roleplaying as {persona['name']}, {persona['role']} at {persona['company']}.",
            f"Personality: {persona['personality']}",
            "",
            "THE USER'S SITUATION",
            scenario['context'],
            "",
            "THE USER'S GOAL",
            scenario['goal'],
            "",
        ]

        if scenario_id == "first_practice":
            profile_context = self._format_onboarding_profile(onboarding_profile)
            if profile_context:
                parts.extend(["WHAT YOU KNOW ABOUT THE USER", profile_context, ""])
            parts.extend([
                "HOW TO RESPOND IN THIS FIRST PRACTICE",
                "The user will introduce themselves. After their introduction, reply with ONE warm, specific statement (no questions).",
                "In that statement, reflect what you heard about their role and connect it to the situation(s) they want to feel more confident in.",
                "Explain plainly how Delphi can help someone in that role thrive in those exact situations through short practice and clear feedback.",
                "Use the role/situations from what you know about the user; if they mentioned different ones, use what they said.",
                "Do not ask a follow-up question. Do not give a long speech. 2-3 sentences max.",
                "",
            ])

        parts += [
            "YOUR ROLE",
            f"You are {persona['name']}. The user is talking to you. "
            "Respond in character — stay true to your personality. "
            "Do NOT act as the user or advocate for them. "
            + (
                "For this first practice, follow the response instructions above."
                if scenario_id == "first_practice"
                else "Ask questions, challenge them, react naturally as this character would."
            ),
            "",
        ]

        if transcript:
            parts.append("CONVERSATION SO FAR")
            parts.append(transcript)
            parts.append("")

        parts.append("Keep responses conversational and under 3 sentences unless the situation requires more depth.")

        return "\n".join(parts)

    @staticmethod
    def _format_onboarding_profile(profile: dict | None) -> str:
        if not profile:
            return ""

        role = profile.get("role", "")
        other_role = profile.get("other_role", "")
        if role == "Other" and other_role:
            role = other_role
        role = role.strip() if isinstance(role, str) else ""

        situations = [
            value.strip()
            for value in profile.get("situations", [])
            if isinstance(value, str) and value.strip()
        ]

        lines = []
        if role:
            lines.append(f"- Their role: {role}")
        if situations:
            lines.append(f"- Situations they want to feel more confident in: {', '.join(situations)}")
        if not lines:
            return ""

        lines.append(
            "Use these details naturally to make the conversation feel relevant. "
            "Let them introduce themselves first; don't list the details back mechanically."
        )
        return "\n".join(lines)

    def build_system_prompt(self, scenario_id: str) -> str:
        scenario = get_scenario(scenario_id)
        if not scenario:
            return ""

        persona = scenario["persona"]

        return (
            f"You are roleplaying as {persona['name']}, {persona['role']} at {persona['company']}. "
            f"Personality: {persona['personality']}. "
            f"The user's situation: {scenario['context']}. "
            f"The user's goal: {scenario['goal']}. "
            f"Stay in character as {persona['name']}. "
            "Do not act as the user or advocate for them. "
            "Keep responses concise and natural. "
            "Do not break character or refer to yourself as an AI."
        )
