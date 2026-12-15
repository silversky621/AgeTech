"""Structured readings of welfare age conditions, checked against the source text.

The rule-based reader (services.welfare_age) hides a service only when its target
text states one clear age condition. Texts it cannot settle — several targets in
one sentence, another person's age, exclusions — are read once by Gemini into
target groups with the applicant's age range (jobs.read_welfare_ages). A reading
changes recommendations only after an admin approves it.

Server test, 2026-12-15 (405 unsure texts): 88% passed the automatic checks
below; the 22 services the readings would hide at age 70 were all right on review.
"""

import re
from typing import NamedTuple

from pydantic import BaseModel, Field
from sqlalchemy import func, literal_column

from app.services.welfare_age import age_expressions, unsure_ages

READER_VERSION = "welfare-age-ai-v2"
MAX_TARGET_CHARS = 3000

SYSTEM = """너는 복지 사업의 '지원 대상' 글에서 나이 조건을 구조화한다. 자격을 판단하지 말고 글에 적힌 것만 옮긴다. JSON 객체 하나만 답한다.

형식:
{"groups":[{"evidence":["원문 조각 그대로"],"applicant_min_age":65,"applicant_max_age":null,"other_person_age":null,"other_conditions":"기초생활수급자"}]}

규칙:
1. groups는 지원받을 수 있는 대상 갈래다. 서로 다른 대상이 나열되면 갈래마다 하나씩 만든다. 번호·기호(1. 2. / - / ① / 가. / ○) 나열뿐 아니라 쉼표·가운뎃점·'및'·'또는'·'나'로 이은 서로 다른 대상도 나눈다. 앞에 붙은 공통 조건(지역·소득·보험료 등)은 모든 갈래의 other_conditions에 넣고, 나이는 그 나이가 직접 꾸미는 대상에만 붙인다.
   예) '저소득층 65세이상 노인 및 장애인 세대' → [65세 이상 노인 세대(65, null, 기타 저소득층)], [장애인 세대(null, null, 기타 저소득층·장애인)]
   예) '자영업자, 금융취약계층, 청년(만 19세~34세)' → [자영업자], [금융취약계층], [청년(19, 34)]
   예) '65세 이상 ①기초수급자 ②차상위 ③기초연금수급자' → 나이가 앞에서 모두를 꾸미므로 세 갈래 모두 65, null
   같은 대상 안에서 지원 수준(전액·일부·금액)만 다른 나열, 선정 순위, 제출 서류, 신청 방법은 갈래로 나누지 않는다. 나이 조건이 전혀 없으면 갈래 하나에 나이를 null로 둔다.
2. evidence는 그 갈래의 근거가 되는 원문 조각 목록이다. 조각마다 원문을 글자 그대로(띄어쓰기·기호 포함) 옮기고, 고치거나 요약하거나 이어 붙이거나 말줄임표를 붙이지 않는다. 떨어진 곳에 있는 내용은 조각을 나눠 담는다(예: ["돌봄서비스가 필요한 65세 이상", "②차상위 계층"]). 조각 하나는 100자 안이다. 사업명에만 나이가 있으면 사업명에서 옮긴다.
3. applicant_min_age와 applicant_max_age는 신청하는 어르신 본인의 나이 범위다. 정수이고 양 끝을 포함한다. '이상'·'이하'는 그 숫자, '초과'는 +1, '미만'은 -1. 예: '65세 이상' → 65, null / '65세 미만' → null, 64 / '19~64세' → 19, 64. '만'은 무시한다. 숫자 없이 '노인'·'어르신'·'고령자'만 있으면 null이다(65로 짐작하지 않는다). 출생연도로 적혀 있으면 null로 두고 other_conditions에 그대로 적는다.
4. '65세 이상 노인이 있는 가구', '노인 단독가구'처럼 어르신 본인이 그 가구원일 수 있으면 본인 나이로 본다. 자녀·아동·손자녀·부모·직계존속·직계비속·배우자·임산부·피부양자 등 다른 사람의 나이와, 효도·효행·부양 수당이나 3대·4대 가정처럼 모시거나 돌보는 사람의 나이는 applicant에 넣지 말고 other_person_age에 '자녀 18세 미만', '부양하는 노인 85세 이상'처럼 적는다. 다른 사람 나이 조건이 없으면 null.
   예) '85세 이상 노인을 부양하는 세대' → applicant null, null / other_person_age '부양하는 노인 85세 이상'
5. '단, 80세 이상 제외'처럼 나이를 빼는 조건은 범위에 반영한다(65세 이상, 단 80세 이상 제외 → 65, 79). 나이가 아닌 제외 조건은 other_conditions에 적는다.
6. other_conditions는 소득·장애·거주·수급·질병 등 나이 외 조건을 40자 안에서 요약한다. 없으면 null."""


class AgeGroup(BaseModel):
    evidence: list[str] = Field(min_length=1, max_length=8)
    applicant_min_age: int | None = None
    applicant_max_age: int | None = None
    other_person_age: str | None = None
    other_conditions: str | None = None


class AgeReading(BaseModel):
    groups: list[AgeGroup] = Field(min_length=1, max_length=15)


def content_key(title, target):
    """SQL hex SHA-256 of the title and target text: one reading per distinct text.

    Constants are inlined, so the expression has no bound parameters.
    """
    text = func.concat(title, func.chr(literal_column("10")), target)
    return func.encode(
        func.sha256(func.convert_to(text, literal_column("'UTF8'"))),
        literal_column("'hex'"),
    )


def user_message(title: str, target: str) -> str:
    return f"사업명: {title}\n지원 대상:\n{target[:MAX_TARGET_CHARS]}"


def _compact(text: str | None) -> str:
    return re.sub(r"\s+", "", text or "")


def verify(title: str, target: str, reading: AgeReading) -> list[str]:
    """Automatic checks; a reading with any problem cannot be approved."""
    problems = set()
    source = _compact(title) + "|" + _compact(target)
    for group in reading.groups:
        for piece in group.evidence:
            if _compact(piece).strip("…").removesuffix("...") not in source:
                problems.add("근거가 원문에 없음")
        numbers = {int(n) for n in re.findall(r"\d{1,3}", " ".join(group.evidence))}
        for value in (group.applicant_min_age, group.applicant_max_age):
            if value is None:
                continue
            if not 0 <= value <= 120:
                problems.add("나이가 범위를 벗어남")
            # '65세 미만' is stored as 64, '64세 초과' as 65.
            elif not {value - 1, value, value + 1} & numbers:
                problems.add("나이 숫자가 근거에 없음")
        low, high = group.applicant_min_age, group.applicant_max_age
        if low is not None and high is not None and low > high:
            problems.add("범위가 뒤집힘")
    return sorted(problems)


# Family allowances name the age of someone the household supports. A reading that
# puts that age on the applicant must never hide the service.
_FAMILY = re.compile(
    r"효도|효행|효드림|봉양|부양|모시는|[34]\s*대|[34]\s*세대|직계\s*존"
)
_MAX_AGE = 120
# A list marker at the start of an evidence piece: '1) ', '가. ', '- ', '○ '.
_MARKER = re.compile(r"^(?:\d{1,2}[).]|[가-하][.)]|[-*•○□◦ㅇ❍①-⑩※])\s*")
_QUOTE_CHARS = 40


class AgeDecision(NamedTuple):
    hide: bool
    fits: bool | None
    note: str | None
    score: int


def _short(piece: str) -> str:
    piece = _MARKER.sub("", " ".join(piece.split()))
    return piece if len(piece) <= _QUOTE_CHARS else piece[: _QUOTE_CHARS - 1] + "…"


def _cue(group: dict, bounds: tuple[int, int] | None = None) -> str:
    """The group's age expression as written in its evidence ('만 70세 이상'),
    with these inclusive bounds if given; else its first piece, shortened."""
    pieces = [" ".join(piece.split()) for piece in group["evidence"]]
    for piece in pieces:
        for start, end, low, high in age_expressions(piece):
            if bounds is None or (low, high) == bounds:
                return piece[start:end].strip()
    return _short(pieces[0])


def decide(groups: list[dict], age: int, title: str, target: str) -> AgeDecision | None:
    """What an approved reading says for this age; None leaves it to read_age."""
    unbounded = []
    for group in groups:
        low, high = group["applicant_min_age"], group["applicant_max_age"]
        if low is None and high is None:
            unbounded.append(group)
        elif (low is None or low <= age) and (high is None or age <= high):
            bounds = (0 if low is None else low, _MAX_AGE if high is None else high)
            return AgeDecision(
                False,
                True,
                f"지원 대상 원문에 ‘{_cue(group, bounds)}’ 안내가 있어요. "
                "세부 조건을 확인해 주세요.",
                1,
            )
    if unbounded:
        free = [group for group in unbounded if not group["other_person_age"]]
        if free:
            quote = _short(free[0]["evidence"][0])
            note = (
                f"지원 대상 원문에 나이 조건이 없는 대상(‘{quote}’)도 있어요. "
                "본인에게 해당하는지 확인해 주세요."
            )
        else:
            # The only ages left are a family member's (a parent cared for, a child).
            note = (
                f"지원 대상 원문에 가족 나이 조건(‘{_cue(unbounded[0])}’)이 있어요. "
                "본인에게 해당하는지 확인해 주세요."
            )
        return AgeDecision(False, None, note, 0)
    if _FAMILY.search(f"{title} {target}"):
        return None
    return AgeDecision(True, False, None, 0)


def hidden_ages(
    groups: list[dict], title: str, target: str, ages=range(50, 101)
) -> list[tuple[int, int]]:
    """Age ranges for which approving this reading hides the service."""
    ranges: list[tuple[int, int]] = []
    for age in unsure_ages(target, title, ages):
        decision = decide(groups, age, title, target)
        if decision is None or not decision.hide:
            continue
        if ranges and ranges[-1][1] == age - 1:
            ranges[-1] = (ranges[-1][0], age)
        else:
            ranges.append((age, age))
    return ranges
