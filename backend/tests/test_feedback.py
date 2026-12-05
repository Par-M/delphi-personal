import json
import pytest

from app.feedback.analyzer import Analyzer
from app.feedback.first_practice import FirstPracticeCoach
from app.feedback.generator import FeedbackGenerator
from app.feedback.service import FeedbackService
from app.models.report import Report
from app.models.session import Session as SessionModel
from app.models.turn import Turn


class _EmptyAI:
    """Forces the deterministic first-practice fallback in tests."""

    def generate(self, prompt: str) -> str:
        return ""


class TestAnalyzer:
    @pytest.fixture
    def analyzer(self):
        return Analyzer()

    def test_analyze_basic_output(self, analyzer):
        user_turns = ["Hi there, nice to meet you!", "I've been building software for 5 years."]
        ai_turns = ["Hello! Tell me about yourself.", "That's impressive."]
        result = analyzer.analyze("networking_event", user_turns, ai_turns)
        assert "overall_score" in result
        assert "strengths" in result
        assert "weaknesses" in result
        assert "confidence_score" in result
        assert "clarity_score" in result
        assert "total_turns" in result
        assert result["total_turns"] == 2
        assert result["total_user_words"] >= 10

    def test_analyze_filler_words(self, analyzer):
        user_turns = ["Um, like, I think this is a good idea actually."]
        ai_turns = ["Go on."]
        result = analyzer.analyze("networking_event", user_turns, ai_turns)
        assert result["filler_word_count"] > 0
        assert "um" in result["filler_words"]
        assert "like" not in result["filler_words"]

    def test_analyze_filler_words_expanded(self, analyzer):
        user_turns = ["Hmm, you know, sort of like I mean honestly I think we should ship it, right?"]
        ai_turns = ["Go on."]
        result = analyzer.analyze("networking_event", user_turns, ai_turns)
        assert result["filler_word_count"] == 0  # context-dependent words are not automatically mistakes

    def test_analyze_strengths_detected(self, analyzer):
        user_turns = ["I built a scalable API that reduced latency by 40%."]
        ai_turns = ["Tell me more."]
        result = analyzer.analyze("job_interview", user_turns, ai_turns)
        assert result["strengths"] == []
        assert any(o["criterion"] == "Action described" and o["observed"] for o in result["rubric_observations"])

    def test_analyze_goal_completion(self, analyzer):
        user_turns = ["Present a compelling case for promotion to Senior Engineer with specific achievements."]
        ai_turns = ["Go on."]
        result = analyzer.analyze("promotion_discussion", user_turns, ai_turns)
        assert result["goal_completion"] == "Not assessed automatically"
        assert result["timed_out"] is False

    def test_analyze_timed_out(self, analyzer):
        user_turns = ["Hello, I'd like to talk about the project."]
        ai_turns = ["Sure."]
        result = analyzer.analyze("workplace_conflict", user_turns, ai_turns, timed_out=True)
        assert result["timed_out"] is True
        assert "Objective not completed" in result["goal_completion"]
        assert "5-minute" in result["goal_completion"]
        assert "Time limit reached" in result["assessment_note"]
        assert len(result["weaknesses"]) > 0
        assert "Time management" in result["weaknesses"][0]


class TestFeedbackGenerator:
    @pytest.fixture
    def generator(self):
        return FeedbackGenerator()

    def test_generate_report_content(self, generator):
        analysis = {
            "overall_score": 75.0,
            "strengths": ["Asks thoughtful questions", "Clear articulation"],
            "weaknesses": ["Overuses filler words"],
            "confidence_score": 70.0,
            "clarity_score": 80.0,
            "filler_word_count": 5,
            "filler_words": ["um", "like"],
            "interruption_count": 0,
            "goal_completion": "partially addressed",
            "total_turns": 4,
            "total_user_words": 120,
            "avg_response_length": 30.0,
        }
        content = generator.generate(analysis, "Networking Event", "Jordan Chen")
        data = json.loads(content)
        assert data["overall_score"] == 75.0
        assert data["scenario"] == "Networking Event"
        assert data["persona"] == "Jordan Chen"
        assert len(data["strengths"]) == 2
        assert len(data["recommendations"]) >= 2
        assert data["metrics"]["confidence"] == 70.0
        assert data["metrics"]["clarity"] == 80.0
        assert data["timed_out"] is False

    def test_generate_report_timed_out(self, generator):
        analysis = {
            "overall_score": None,
            "strengths": [],
            "weaknesses": ["Time management: 5 minutes expired"],
            "goal_completion": "Objective not completed — 5-minute time limit expired",
            "timed_out": True,
            "filler_word_count": 0,
            "filler_words": [],
            "total_turns": 1,
            "total_user_words": 15,
            "avg_response_length": 15.0,
            "rubric_observations": [],
        }
        content = generator.generate(analysis, "Job Interview", "Alex Rivera", timed_out=True)
        data = json.loads(content)
        assert data["timed_out"] is True
        assert data["time_limit_seconds"] == 300
        assert "5-minute time limit expired" in data["summary"]
        assert any("pacing" in r.lower() for r in data["recommendations"])


class TestFirstPracticeCoach:
    @pytest.fixture
    def coach(self):
        return FirstPracticeCoach(ai_service=_EmptyAI())

    def test_fallback_is_grounded_in_transcript_and_profile(self, coach):
        user_turns = [
            "Hi, I'm Maya. I'm a product manager and I want to get better at "
            "giving feedback to my team."
        ]
        review = coach.review(
            user_turns,
            ["Nice to meet you, Maya."],
            profile={"role": "Product Manager", "situations": ["Giving feedback"]},
        )
        assert review["assessment_method"] == "first_practice_coach_fallback_v1"
        assert "Maya" in review["summary"]
        assert review["time_limit_seconds"] == 60
        assert isinstance(review["overall_score"], int)
        assert 0 <= review["overall_score"] <= 100
        headings = {section["heading"] for section in review["feedback_sections"]}
        assert {"What you said", "How it landed", "A stronger version"} <= headings
        assert any("giving feedback" in strength.lower() for strength in review["strengths"])
        assert review["suggested_responses"][0]["response"]
        assert review["transcript_examples"][0]["quote"].startswith("Hi, I'm Maya")

    def test_empty_review_explains_the_next_step(self, coach):
        review = coach.review([], [], profile=None, timed_out=True)
        assert review["transcript_examples"] == []
        assert "no introduction" in review["summary"].lower()
        assert review["timed_out"] is True


class _FakeAdvisor:
    def suggest(self, scenario, analysis, rag_context, user_turns=None):
        return {
            "recommendations": [
                'You said: "Hi, I\'m Sam." Research suggests leading with name, role, and value. Try saying: "Hi, I\'m Sam, a designer who helps teams simplify products."'
            ],
            "suggested_responses": [
                {"weakness": "intro clarity", "response": "Hi, I'm Sam, a designer who helps teams simplify products."}
            ],
        }


class TestFeedbackService:
    @pytest.fixture
    def service(self):
        return FeedbackService()

    def test_generate_report_sets_status_ready(self, db_session, service):
        from app.models.user import User
        user = User(id="fb-test-user", clerk_id="fb-clerk", email="fb@test.com")
        db_session.add(user)
        db_session.flush()

        session = SessionModel(user_id="fb-test-user", scenario="job_interview", status="completed")
        db_session.add(session)
        db_session.flush()

        report = Report(
            user_id="fb-test-user",
            session_id=session.id,
            title="Test Report",
            status="generating",
        )
        db_session.add(report)
        db_session.commit()

        service.generate_report(db_session, report.id)

        updated = db_session.query(Report).filter(Report.id == report.id).first()
        assert updated.status == "ready"
        assert updated.content != ""
        data = json.loads(updated.content)
        assert "overall_score" in data
        assert "metrics" in data

    def test_generate_report_with_turns(self, db_session, service):
        from app.models.user import User
        user = User(id="fb-user-2", clerk_id="fb-clerk-2", email="fb2@test.com")
        db_session.add(user)
        db_session.flush()

        session = SessionModel(user_id="fb-user-2", scenario="networking_event", status="completed")
        db_session.add(session)
        db_session.flush()

        db_session.add(Turn(session_id=session.id, speaker="ai", content="Hi, I'm Jordan."))
        db_session.add(Turn(session_id=session.id, speaker="user", content="Hi Jordan, I'm excited to be here!"))
        db_session.add(Turn(session_id=session.id, speaker="ai", content="What brings you to the event?"))
        db_session.add(Turn(session_id=session.id, speaker="user", content="I built a startup and I'm looking for connections."))

        report = Report(
            user_id="fb-user-2",
            session_id=session.id,
            title="Test Report",
            status="generating",
        )
        db_session.add(report)
        db_session.commit()

        service.generate_report(db_session, report.id)

        updated = db_session.query(Report).filter(Report.id == report.id).first()
        assert updated.status == "ready"
        data = json.loads(updated.content)
        assert data["metrics"]["total_turns"] == 2
        assert data["metrics"]["total_user_words"] > 0
        assert "networking" in data["scenario"].lower()
        assert data["rubric_observations"]
        assert data["assessment_method"] == "transcript_observations_v1"
        assert data["timed_out"] is False

    def test_generate_report_timed_out_session(self, db_session, service):
        from app.models.user import User
        user = User(id="fb-user-timed-out", clerk_id="fb-clerk-to", email="fb-to@test.com")
        db_session.add(user)
        db_session.flush()

        session = SessionModel(
            user_id="fb-user-timed-out",
            scenario="performance_review",
            status="timed_out",
        )
        db_session.add(session)
        db_session.flush()

        # Session timed out before any user turns were submitted
        db_session.add(Turn(session_id=session.id, speaker="ai", content="Let's start with how you think the quarter went."))

        report = Report(
            user_id="fb-user-timed-out",
            session_id=session.id,
            title="Feedback — Performance Review (Timed Out)",
            status="generating",
        )
        db_session.add(report)
        db_session.commit()

        service.generate_report(db_session, report.id)

        updated = db_session.query(Report).filter(Report.id == report.id).first()
        assert updated.status == "ready"
        assert "(Timed Out)" in updated.title
        data = json.loads(updated.content)
        assert data["timed_out"] is True
        assert data["metrics"]["total_turns"] == 0
        assert "Objective not completed — 5-minute time limit expired" == data["goal_completion"]
        assert "5-minute time limit expired" in data["summary"]

    def test_first_practice_report_is_detailed_and_grounded(self, db_session):
        from app.models.user import User

        user = User(
            id="fb-first",
            clerk_id="fb-first-clerk",
            email="first@test.com",
            onboarding_profile={"role": "Designer", "situations": ["Networking"]},
        )
        db_session.add(user)
        db_session.flush()

        session = SessionModel(user_id="fb-first", scenario="first_practice", status="timed_out")
        db_session.add(session)
        db_session.flush()
        db_session.add(Turn(session_id=session.id, speaker="ai", content="Introduce yourself."))
        db_session.add(
            Turn(
                session_id=session.id,
                speaker="user",
                content=(
                    "Hi, I'm Sam. I'm a designer and I'd like to get better at networking "
                    "so I can feel more confident meeting new people."
                ),
            )
        )

        report = Report(
            user_id="fb-first",
            session_id=session.id,
            title="Feedback",
            status="generating",
        )
        db_session.add(report)
        db_session.commit()

        first_practice_service = FeedbackService(
            coach=FirstPracticeCoach(ai_service=_EmptyAI()),
            advisor=_FakeAdvisor(),
        )
        first_practice_service.rag.retrieve_context = lambda *a, **k: "[Source: MorkSensei-Introduceyourself.pdf]\nLead with name, role, and value."
        first_practice_service.generate_report(db_session, report.id)

        updated = db_session.query(Report).filter(Report.id == report.id).first()
        assert updated.status == "ready"
        assert "(Timed Out)" not in updated.title
        data = json.loads(updated.content)
        assert data["scenario_id"] == "first_practice"
        assert data["timed_out"] is False
        assert isinstance(data["overall_score"], int)
        assert 0 <= data["overall_score"] <= 100
        assert data["feedback_sections"]
        assert data["transcript"]
        assert data["profile"]["role"] == "Designer"
        assert "Sam" in data["summary"]
        assert data["assessment_method"].startswith("first_practice_coach")
        assert data["references"][0]["source"] == "MorkSensei-Introduceyourself.pdf"
        assert "You said:" in data["recommendations"][0]

    def test_get_report_nonexistent(self, db_session, service):
        report = service.get_report(db_session, "no-session", "no-user")
        assert report is None
