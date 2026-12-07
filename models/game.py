from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field


class HintType(str, Enum):
    FIRST_LETTER = "first_letter"
    CATEGORY = "category"
    BONUS_QUESTIONS = "bonus_questions"


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=500)


class GuessRequest(BaseModel):
    guess: str = Field(min_length=1, max_length=100)


class HintRequest(BaseModel):
    hint: HintType


class GameStatus(BaseModel):
    session_id: str
    status: Literal["active", "finished"]
    welcome_message: str
    normal_used: int
    normal_remaining: int
    bonus_used: int
    bonus_remaining: int
    bonus_unlocked: bool
    hints_used: list[HintType]
    hint_penalties: int
    current_score: int
    total_score: int
    history: list[dict]
    hint_values: dict
