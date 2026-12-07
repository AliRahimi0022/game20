import asyncio
import re
import unicodedata
import uuid
from dataclasses import dataclass, field
from datetime import datetime

from app.services.ai import AIAdapter


HINT_PENALTIES = {
    "first_letter": 20,
    "category": 10,
    "bonus_questions": 15,
}


def normalize_persian(value: str) -> str:
    value = value.strip()
    value = re.sub(r"[\s\u200c]+", " ", value)
    value = value.replace("ي", "ی").replace("ك", "ک")
    value = "".join(
        char
        for char in value
        if unicodedata.category(char) not in {"Mn", "Mc", "Me"}
    )
    return value.strip()


@dataclass
class GameSession:
    secret_word: str
    category: str
    session_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: str = "active"
    normal_used: int = 0
    bonus_used: int = 0
    bonus_unlocked: bool = False
    hints_used: set[str] = field(default_factory=set)
    hint_values: dict = field(default_factory=dict)
    history: list[dict] = field(default_factory=list)
    total_score: int = 0
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    created_at: datetime = field(default_factory=datetime.utcnow)

    def hint_penalties(self) -> int:
        return sum(HINT_PENALTIES[h] for h in self.hints_used)

    def current_score(self) -> int:
        if self.status == "finished":
            return 0
        return max(0, 100 - 4 * self.normal_used - self.hint_penalties())


class SessionStore:
    def __init__(self, ai: AIAdapter):
        self.ai = ai
        self.sessions: dict[str, GameSession] = {}
        self.lock = asyncio.Lock()

    async def create(self) -> GameSession:
        word, category = await self.ai.generate_secret()
        session = GameSession(secret_word=normalize_persian(word), category=category)
        async with self.lock:
            self.sessions[session.session_id] = session
        return session

    async def get(self, session_id: str) -> GameSession:
        async with self.lock:
            session = self.sessions.get(session_id)
        if session is None:
            raise KeyError(session_id)
        return session


def public_status(session: GameSession) -> dict:
    return {
        "session_id": session.session_id,
        "status": session.status,
        "welcome_message": "به ۲۰ سؤال خوش آمدی! کلمه مخفی را حدس بزن.",
        "normal_used": session.normal_used,
        "normal_remaining": max(0, 20 - session.normal_used),
        "bonus_used": session.bonus_used,
        "bonus_remaining": 3 - session.bonus_used if session.bonus_unlocked else 0,
        "bonus_unlocked": session.bonus_unlocked,
        "hints_used": sorted(session.hints_used),
        "hint_penalties": session.hint_penalties(),
        "current_score": session.current_score(),
        "total_score": session.total_score,
        "history": session.history,
        "hint_values": session.hint_values,
    }
