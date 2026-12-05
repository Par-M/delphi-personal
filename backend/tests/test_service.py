import pytest

from app.conversations.gemini_client import MockAIService
from app.conversations.schemas import OnboardingProfile
from app.conversations.service import ConversationService
from app.models.session import Session as SessionModel
from app.models.turn import Turn
from app.models.user import User


@pytest.fixture
def service():
    return ConversationService(ai_service=MockAIService())


@pytest.fixture
def user_id():
    return "test-user-id"


class TestConversationService:
    def test_create_session(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        assert session.id is not None
        assert session.scenario == "networking_event"
        assert session.user_id == user_id
        assert session.status == "active"
        assert session.title == "Networking Event"

    def test_create_session_invalid_scenario(self, db_session, service, user_id):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            service.create_session(db_session, user_id, "nonexistent")
        assert exc.value.status_code == 400

    def test_get_session(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        retrieved = service.get_session(db_session, session.id, user_id)
        assert retrieved.id == session.id
        assert retrieved.user_id == user_id

    def test_get_session_not_found(self, db_session, service, user_id):
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            service.get_session(db_session, "nonexistent-id", user_id)
        assert exc.value.status_code == 404

    def test_get_session_wrong_user(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            service.get_session(db_session, session.id, "different-user")
        assert exc.value.status_code == 404

    def test_delete_session(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        service.delete_session(db_session, session.id, user_id)
        assert db_session.query(SessionModel).count() == 0

    def test_get_turns_has_opening_line(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        turns = service.get_turns(db_session, session.id)
        assert len(turns) == 1
        assert turns[0].speaker == "ai"
        assert "Jordan" in turns[0].content

    def test_respond_creates_turns(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        ai_turn = service.respond(db_session, session.id, user_id, "Hello there!")
        assert ai_turn.speaker == "ai"
        assert ai_turn.content != ""
        assert ai_turn.session_id == session.id

        turns = db_session.query(Turn).filter(Turn.session_id == session.id).order_by(Turn.created_at).all()
        assert len(turns) == 3
        assert turns[0].speaker == "ai"
        assert turns[1].speaker == "user"
        assert turns[1].content == "Hello there!"
        assert turns[2].speaker == "ai"
        assert turns[2].id == ai_turn.id

    def test_respond_inactive_session(self, db_session, service, user_id):
        session = service.create_session(db_session, user_id, "networking_event")
        session.status = "completed"
        db_session.commit()

        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            service.respond(db_session, session.id, user_id, "Hello")
        assert exc.value.status_code == 400

    def test_first_practice_saves_and_uses_onboarding_profile(self, db_session, service, user_id):
        profile = OnboardingProfile(situations=["Networking"], role="Nurse", other_role="")
        session = service.create_session(db_session, user_id, "first_practice", profile)

        user = db_session.get(User, user_id)
        assert user.onboarding_profile == {
            "situations": ["Networking"],
            "role": "Nurse",
            "other_role": "",
        }

        captured = {}

        class SpyAI:
            def generate(self, prompt):
                captured["prompt"] = prompt
                return "Nice to meet you."

        service.ai_service = SpyAI()
        service.respond(db_session, session.id, user_id, "Hi, I'm Ada.")
        assert "Their role: Nurse" in captured["prompt"]
        assert "Networking" in captured["prompt"]

    def test_respond_after_time_limit_expired(self, db_session, service, user_id):
        from datetime import datetime, timezone, timedelta
        session = service.create_session(db_session, user_id, "networking_event")
        # Simulate created 301 seconds ago
        session.created_at = datetime.now(timezone.utc) - timedelta(seconds=301)
        db_session.commit()

        from fastapi import HTTPException
        with pytest.raises(HTTPException) as exc:
            service.respond(db_session, session.id, user_id, "Hello after timeout")
        assert exc.value.status_code == 400
        assert "time limit expired" in exc.value.detail.lower()
        db_session.refresh(session)
        assert session.status == "timed_out"
