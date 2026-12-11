import os
import json
from openai import OpenAI, BadRequestError
from dotenv import load_dotenv

load_dotenv()

OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "openai/gpt-4.1-mini")

client = OpenAI(
    api_key=os.environ["OPENROUTER_API_KEY"],
    base_url="https://openrouter.ai/api/v1",
    timeout=45.0,
)


def _chat_completion(prompt, *, max_tokens, temperature):
    """Выполняет запрос к OpenRouter с отключённым reasoning, чтобы бюджет токенов не сгорал до ответа."""
    kwargs = dict(
        model=OPENROUTER_MODEL,
        messages=[{"role": "user", "content": prompt}],
        max_tokens=max_tokens,
        temperature=temperature,
    )
    try:
        response = client.chat.completions.create(
            **kwargs,
            extra_body={"reasoning": {"effort": "none"}},
        )
    except BadRequestError as e:
        if "reasoning" not in str(e).lower():
            raise
        response = client.chat.completions.create(**kwargs)

    text = (response.choices[0].message.content or "").strip()
    if not text:
        finish_reason = response.choices[0].finish_reason
        raise RuntimeError(
            f"ИИ вернул пустой ответ (модель: {response.model}, причина: {finish_reason})"
        )
    return text


def _parse_json_response(text):
    """Извлекает JSON из ответа модели, убирая Markdown-обёртку и лишний текст."""
    cleaned = text.replace("```json", "").replace("```", "").strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            return json.loads(cleaned[start : end + 1])
        raise
    



NORMAL_TIME = {
    "algo": 100,
    "coding": 100,
    "design": 100,
    "entrepreneur": 100,
    "teamwork": 100
}

MODULE_NAMES = {
    "algo": "Алгоритмическое мышление",
    "coding": "Кодинг",
    "design": "Дизайн-мышление",
    "entrepreneur": "Предпринимательство",
    "teamwork": "Командная работа"
}

def get_ai_recommendations(name, scores, profile, time_spent=None):
    scores_text = "\n".join([
        f"- {MODULE_NAMES[k]}: {v}%" for k, v in scores.items()
    ])

    time_text = ""
    if time_spent:
        slow_modules = []
        for mod, seconds in time_spent.items():
            normal = NORMAL_TIME.get(mod, 100)
            if seconds > normal * 1.5:
                slow_modules.append(MODULE_NAMES.get(mod, mod))

        if slow_modules:
            time_text = f"\nСтудент долго думал над модулями: {', '.join(slow_modules)}. Это может говорить о трудностях в этих областях."

    prompt = f"""
Ты — карьерный советник в сфере IT. Студент {name} прошёл тест на IT-компетенции.

Результаты:
{scores_text}
Профиль: {profile}
{time_text}

Дай персональные рекомендации на русском языке:
1. Что у студента получается хорошо (сильные стороны)
2. Что стоит развить (слабые стороны)
3. Какую IT-роль стоит рассмотреть
4. Конкретные ресурсы для обучения (курсы, книги, платформы)

Если были модули где студент долго думал — упомяни их отдельно и дай конкретный совет.
Пиши дружелюбно, как наставник. Ровно 150-200 слов — не больше и не меньше. Обязательно заверши мысль до конца. Не используй markdown, решётки, звёздочки — только обычный текст.
"""

    return _chat_completion(prompt, max_tokens=2000, temperature=0.7)

def get_teams(students):
    if not students:
        return []

    by_id = {idx: s for idx, s in enumerate(students, start=1)}

    students_text = "\n".join([
        f"{idx}. {r['name']} | профиль: {r['profile']} | алго: {r['algo']}%, кодинг: {r['coding']}%, дизайн: {r['design']}%, бизнес: {r['entrepreneur']}%, команда: {r['teamwork']}%"
        for idx, r in by_id.items()
    ])

    prompt = f"""
Ты — HR-специалист. Распредели ВСЕХ студентов ({len(students)} чел.) на сбалансированные команды по 4-5 человек для хакатона.

Студенты и их компетенции:
{students_text}

Правила:
1. Каждый студент должен попасть ровно в одну команду (используй его числовой id из списка). НЕ дублируй студентов между командами.
2. Команды могут быть размером 4 или 5 человек, чтобы сумма участников точно равнялась {len(students)}.
3. Каждая команда сбалансирована — разные профили в одной команде.
4. В каждой команде желательно иметь разработчика, аналитика и человека с сильной командной работой.
5. В поле description пиши понятным русским языком без числовых id студентов.

Верни ТОЛЬКО валидный JSON без лишнего текста:
{{
  "teams": [
    {{
      "members": [
        {{"id": 1, "role": "роль в команде"}}
      ],
      "description": "Краткое обоснование на русском, почему эта команда сбалансирована"
    }}
  ]
}}
"""

    max_tokens = max(3500, len(students) * 80)
    text = _chat_completion(prompt, max_tokens=max_tokens, temperature=0.5)

    try:
        result = _parse_json_response(text)
    except Exception as e:
        print(f"Ошибка парсинга команд: {e}\nТекст: {text[:500]}")
        raise RuntimeError("Не удалось разобрать ответ ИИ при формировании команд") from e

    raw_teams = result.get("teams")
    if not isinstance(raw_teams, list) or not raw_teams:
        raise RuntimeError("ИИ вернул некорректный список команд")

    id_by_name = {s["name"].strip().lower(): idx for idx, s in by_id.items() if s.get("name")}
    seen_ids = set()
    teams = []
    for raw_team in raw_teams:
        members = []
        for m in raw_team.get("members") or []:
            if not isinstance(m, dict):
                continue
            sid = None
            raw_id = m.get("id")
            if raw_id is not None:
                try:
                    candidate = int(raw_id)
                    if candidate in by_id:
                        sid = candidate
                except (TypeError, ValueError):
                    sid = None
            if sid is None and m.get("name"):
                sid = id_by_name.get(str(m["name"]).strip().lower())
            if sid is None or sid in seen_ids:
                continue

            seen_ids.add(sid)
            student = by_id[sid]
            members.append({
                "name": student.get("name"),
                "profile": student.get("profile"),
                "algo": student.get("algo"),
                "coding": student.get("coding"),
                "design": student.get("design"),
                "entrepreneur": student.get("entrepreneur"),
                "teamwork": student.get("teamwork"),
                "role": m.get("role") or student.get("profile"),
            })
        if members:
            teams.append({
                "members": members,
                "description": raw_team.get("description", ""),
            })

    if not teams:
        raise RuntimeError("ИИ не вернул ни одного корректного участника команд")

    # Если модель кого-то пропустила, добавляем в самые маленькие команды.
    for sid, student in by_id.items():
        if sid not in seen_ids:
            smallest = min(teams, key=lambda t: len(t["members"]))
            smallest["members"].append({
                "name": student.get("name"),
                "profile": student.get("profile"),
                "algo": student.get("algo"),
                "coding": student.get("coding"),
                "design": student.get("design"),
                "entrepreneur": student.get("entrepreneur"),
                "teamwork": student.get("teamwork"),
                "role": student.get("profile"),
            })

    # Если после дедупликации остались слишком маленькие команды, выравниваем за счёт команд > 4 чел.
    if len(students) >= 4:
        while True:
            smallest = min(teams, key=lambda t: len(t["members"]))
            largest = max(teams, key=lambda t: len(t["members"]))
            if len(smallest["members"]) >= 4 or len(largest["members"]) <= 4:
                break
            smallest["members"].append(largest["members"].pop())

    return teams

def generate_questions():
    prompt = """
Сгенерируй тест из 25 вопросов для оценки IT-компетенций студентов.
5 вопросов на каждый модуль: algo, coding, design, entrepreneur, teamwork.

Верни ТОЛЬКО валидный JSON без лишнего текста в таком формате:
{
  "modules": [
    {
      "id": "algo",
      "label": "Алгоритмическое мышление",
      "weight": 0.20,
      "questions": [
        {
          "id": "algo_1",
          "text": "текст вопроса",
          "options": ["вариант А", "вариант Б", "вариант В", "вариант Г"],
          "correct": 0,
          "difficulty": "easy",
          "points": 10
        }
      ]
    }
  ]
}

Правила:
- difficulty: "easy" = 10 points, "medium" = 20 points
- Вопросы на русском языке
- correct — индекс правильного ответа (0, 1, 2 или 3)
- Модули: algo(weight 0.20), coding(0.20), design(0.20), entrepreneur(0.20), teamwork(0.20)
- Вопросы разнообразные, не повторяющиеся
- Только JSON, никакого лишнего текста
"""

    text = _chat_completion(prompt, max_tokens=6000, temperature=0.9)
    print("=== ОТВЕТ МОДЕЛИ ===")
    print(text[:500])
    print("===================")
    try:
        return _parse_json_response(text)
    except json.JSONDecodeError:
        # Восстанавливаем обрезанный JSON, закрывая незавершённые массивы и объекты.
        cleaned = text.replace("```json", "").replace("```", "").strip().rstrip()
        if not cleaned.endswith("}"):
            cleaned += "]}" * max(0, cleaned.count("[") - cleaned.count("]"))
        cleaned += "}" * max(0, cleaned.count("{") - cleaned.count("}"))
        return json.loads(cleaned)
