"""AI 레시피 추천 (Azure OpenAI).

AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY / AZURE_OPENAI_DEPLOYMENT 가 설정되어 있으면
Azure OpenAI 에 요청하고, 없으면 간단한 규칙 기반 추천으로 대신한다(로컬 개발·테스트용).
"""
import os

SYSTEM_PROMPT = (
    "너는 자취생과 1인 가구를 돕는 한국어 요리 도우미야. "
    "사용자가 가진 재료를 최대한 활용하고, 집에 흔히 있는 기본 양념(소금, 후추, 간장, 설탕, 식용유 등)만 추가로 써도 돼. "
    "유통기한이 임박한 재료를 우선 사용해. 초보자도 따라 할 수 있게 써 줘."
)


def is_configured() -> bool:
    return all(os.getenv(k) for k in ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT"))


def build_prompt(names: list[str], urgent: list[str], servings: int, extra: str) -> str:
    lines = [f"가진 재료: {', '.join(names)}"]
    if urgent:
        lines.append(f"유통기한 임박 재료(우선 사용): {', '.join(urgent)}")
    lines.append(f"인분: {servings}인분")
    if extra:
        lines.append(f"추가 요청: {extra}")
    lines.append(
        "만들 수 있는 요리 2가지를 추천해 줘. 각 요리마다 아래 형식의 마크다운으로 써 줘.\n"
        "### 요리 이름\n- 조리 시간 / 난이도\n- 필요한 재료 (가진 재료 중 사용하는 것 + 추가로 필요한 기본 양념)\n"
        "1. 조리 순서 (5단계 이내)"
    )
    return "\n".join(lines)


def recommend(names: list[str], urgent: list[str], servings: int = 1, extra: str = "") -> tuple[str, str]:
    """(레시피 마크다운, 사용한 엔진 이름)을 돌려준다."""
    prompt = build_prompt(names, urgent, servings, extra)
    if not is_configured():
        return _fallback(names, urgent), "규칙 기반 (Azure OpenAI 미설정)"

    from openai import AzureOpenAI
    client = AzureOpenAI(
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        api_version=os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"),
    )
    resp = client.chat.completions.create(
        model=os.environ["AZURE_OPENAI_DEPLOYMENT"],
        messages=[{"role": "system", "content": SYSTEM_PROMPT},
                  {"role": "user", "content": prompt}],
        temperature=0.7,
        max_tokens=900,
    )
    return resp.choices[0].message.content.strip(), f"Azure OpenAI ({os.environ['AZURE_OPENAI_DEPLOYMENT']})"


def _fallback(names: list[str], urgent: list[str]) -> str:
    main = (urgent or names)[:3]
    joined = ", ".join(main)
    return (
        f"### {main[0]} 볶음밥\n- 조리 시간 15분 / 쉬움\n- 재료: {joined}, 밥, 간장, 식용유\n"
        f"1. {joined}을(를) 잘게 썬다.\n2. 팬에 기름을 두르고 재료를 볶는다.\n"
        "3. 밥을 넣고 간장으로 간한 뒤 고루 볶는다.\n\n"
        f"### {main[0]} 된장찌개\n- 조리 시간 20분 / 보통\n- 재료: {joined}, 된장, 물\n"
        "1. 냄비에 물을 끓이고 된장을 푼다.\n2. 단단한 재료부터 넣어 끓인다.\n3. 간을 보고 마무리한다.\n\n"
        "> Azure OpenAI 가 설정되지 않아 기본 추천을 보여주고 있어요."
    )
