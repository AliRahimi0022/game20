import httpx
from fastapi import APIRouter, HTTPException, Request

from app.game.session_store import HINT_PENALTIES, normalize_persian, public_status
from app.models.game import GuessRequest, HintRequest, QuestionRequest

router = APIRouter(prefix="/api/game")


def get_store(request: Request):
    return request.app.state.store


def ai_provider_error(error: Exception) -> HTTPException:
    if isinstance(error, httpx.HTTPStatusError):
        status = error.response.status_code
        if status == 429:
            return HTTPException(
                503,
                "سهمیه یا محدودیت درخواست‌های مدل پر شده است؛ سهمیه، پرداخت و دسترسی مدل را در Google AI Studio بررسی کن.",
            )
        if status in {401, 403}:
            return HTTPException(
                503,
                "کلید API معتبر نیست یا اجازه استفاده از این مدل را ندارد.",
            )
        if status == 404:
            return HTTPException(
                503,
                "مدل یا نشانی API پیدا نشد؛ AI_MODEL و AI_API_BASE_URL را بررسی کن.",
            )
        if status == 400:
            return HTTPException(
                502,
                "Google درخواست را با خطای 400 رد کرد؛ معتبر بودن کلید Gemini، دسترسی مدل برای این کلید و تنظیمات درخواست را بررسی کن.",
            )
        if status in {502, 503, 504}:
            return HTTPException(
                503,
                "سرویس Gemini پس از چند تلاش هنوز در دسترس نیست؛ کمی بعد دوباره تلاش کن.",
            )
        return HTTPException(
            502,
            f"سرویس هوش مصنوعی درخواست را نپذیرفت (HTTP {status})؛ تنظیمات مدل را بررسی کن.",
        )

    if isinstance(error, httpx.TimeoutException):
        return HTTPException(504, "پاسخ سرویس هوش مصنوعی دیر رسید؛ دوباره تلاش کن.")
    if isinstance(error, httpx.RequestError):
        return HTTPException(503, "ارتباط با سرویس هوش مصنوعی برقرار نشد.")
    if isinstance(error, (ValueError, KeyError, TypeError)):
        return HTTPException(502, "پاسخ سرویس هوش مصنوعی قابل پردازش نبود.")
    return HTTPException(503, "سرویس هوش مصنوعی موقتاً در دسترس نیست.")


@router.post("/start")
async def start(request: Request):
    store = get_store(request)
    try:
        session = await store.create()
    except (
        httpx.HTTPStatusError,
        httpx.TimeoutException,
        httpx.RequestError,
        ValueError,
        KeyError,
        TypeError,
    ) as error:
        raise ai_provider_error(error) from error
    return public_status(session)


@router.get("/{session_id}/status")
async def status(session_id: str, request: Request):
    try:
        session = await get_store(request).get(session_id)
    except KeyError:
        raise HTTPException(404, "بازی پیدا نشد")
    return public_status(session)


@router.post("/{session_id}/question")
async def ask_question(session_id: str, body: QuestionRequest, request: Request):
    store = get_store(request)
    try:
        session = await store.get(session_id)
    except KeyError:
        raise HTTPException(404, "بازی پیدا نشد")

    async with session.lock:
        if session.status == "finished":
            raise HTTPException(409, "این بازی تمام شده است")

        is_bonus = session.normal_used >= 20
        if is_bonus:
            if not session.bonus_unlocked:
                raise HTTPException(409, "سؤال‌های جایزه هنوز فعال نشده‌اند")
            if session.bonus_used >= 3:
                raise HTTPException(409, "سؤال‌های جایزه تمام شده‌اند")
        elif session.normal_used >= 20:
            raise HTTPException(409, "سؤال‌های معمولی تمام شده‌اند")

        try:
            answer = await store.ai.answer_question(
                session.secret_word,
                session.category,
                body.question.strip(),
                session.history,
            )
        except (
            httpx.HTTPStatusError,
            httpx.TimeoutException,
            httpx.RequestError,
            ValueError,
            KeyError,
            TypeError,
        ) as error:
            provider_error = ai_provider_error(error)
            provider_error.detail = (
                f"{provider_error.detail} فرصت سؤال کم نشد."
            )
            raise provider_error from error

        if answer not in {"YES", "NO", "INVALID"}:
            raise HTTPException(502, "پاسخ نامعتبر از هوش مصنوعی دریافت شد")

        if answer == "INVALID":
            return {
                "answer": "INVALID",
                "message": "این سؤال واضح نیست؛ لطفاً دوباره بازنویسی کن.",
                **public_status(session),
            }

        if is_bonus:
            session.bonus_used += 1
        else:
            session.normal_used += 1
        session.history.append(
            {
                "question": body.question.strip(),
                "answer": "آره" if answer == "YES" else "نه",
                "type": "bonus" if is_bonus else "normal",
            }
        )
        return {
            "answer": "آره" if answer == "YES" else "نه",
            "message": None,
            **public_status(session),
        }


@router.post("/{session_id}/hint")
async def use_hint(session_id: str, body: HintRequest, request: Request):
    store = get_store(request)
    try:
        session = await store.get(session_id)
    except KeyError:
        raise HTTPException(404, "بازی پیدا نشد")

    async with session.lock:
        if session.status == "finished":
            raise HTTPException(409, "این بازی تمام شده است")
        hint = body.hint.value
        if hint in session.hints_used:
            raise HTTPException(409, "این راهنما قبلاً استفاده شده است")

        session.hints_used.add(hint)
        if hint == "first_letter":
            value = session.secret_word[0]
            session.hint_values[hint] = value
        elif hint == "category":
            session.hint_values[hint] = session.category
        else:
            session.bonus_unlocked = True
            session.hint_values[hint] = "3 سؤال جایزه فعال شد"

        return {
            "hint": hint,
            "value": session.hint_values[hint],
            "penalty": HINT_PENALTIES[hint],
            **public_status(session),
        }


@router.post("/{session_id}/guess")
async def submit_guess(session_id: str, body: GuessRequest, request: Request):
    store = get_store(request)
    try:
        session = await store.get(session_id)
    except KeyError:
        raise HTTPException(404, "بازی پیدا نشد")

    async with session.lock:
        if session.status == "finished":
            raise HTTPException(409, "حدس نهایی قبلاً ثبت شده است")

        guessed = normalize_persian(body.guess)
        secret = normalize_persian(session.secret_word)
        correct = guessed == secret
        final_score = (
            max(0, 100 - 4 * session.normal_used - session.hint_penalties())
            if correct
            else 0
        )
        session.status = "finished"
        session.total_score += final_score

        return {
            "correct": correct,
            "secret_word": secret,
            "category": session.category,
            "final_score": final_score,
            "total_score": session.total_score,
            "normal_used": session.normal_used,
            "bonus_used": session.bonus_used,
            "hint_penalties": session.hint_penalties(),
            "base_score": 100,
            "question_penalty": 4 * session.normal_used,
            "score_breakdown": {
                "base": 100,
                "question_penalty": 4 * session.normal_used,
                "hint_penalty": session.hint_penalties(),
                "final": final_score,
            },
            "hints_used": sorted(session.hints_used),
        }
