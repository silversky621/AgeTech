"""Read age conditions from welfare target text without hiding services by mistake.

A service is hidden only when its target text states one clear age condition
for the applicant. When an age belongs to someone else (a child, a parent being
cared for), sits next to an exclusion, or is one item among several target
groups, the service stays visible with a note to check the age condition.
"""

import re
from typing import NamedTuple

_AGE_BAND = re.compile(
    r"(?:만\s*)?(\d{1,3})\s*(?:세\s*)?(?:이상\s*)?"
    r"(?:[~～∼–-]|부터)\s*(?:만\s*)?(\d{1,3})\s*세\s*(이하|미만|까지)?"
)
_AGE_BOUND = re.compile(r"(?:만\s*)?(\d{1,3})\s*세\s*(이상|초과|이하|미만)")
_ANY_AGE = re.compile(r"전\s*연령|모든\s*연령|(?:연령|나이)\s*(?:제한\s*)?(?:없|무관)")
# Ages next to these words describe a child, a cared-for parent or another
# household member, not the person applying.
_OTHER_PERSON = re.compile(
    r"아동|자녀|손자녀|자\(|부모|조부모|직계\s*존|직계\s*비속|존비속|청소년|영유아|"
    r"부양|봉양|모시|양육|배우자|효도\s*대상|피부양|세대원|가구원"
)
# Family-care allowances name the age of the cared-for elder; the applicant is
# the family member who lives with them.
_CARE_TITLE = re.compile(r"효도|효행|봉양|부양|모시는|한부모|노부모")
_EXCLUSION = re.compile(r"제외|불가")
# Two or more list markers or target headings mean the text describes several
# targets or programs. Bullet symbols count even when glued to the previous word.
_ENUMERATION = re.compile(
    r"(?:^|\s)(?:\d{1,2}\)|\d{1,2}\.(?!\d)|[가-하]\.|-\s|※)|[*①-⑩ㅇ○□◦•]"
)
_TARGET_HEADING = re.compile(r"\(대상자?\)|대상자?\s*[:：]")
_LIST_SEPARATOR = re.compile(r"[,，、·ㆍ/]|\s및\s|\s또는\s")
_CLAUSE_BOUNDARY = re.compile(
    r"\n|(?<=[.。!?])\s|※|\*|\s-\s|\s(?:\d{1,2}\)|[가-하]\.|[①-⑩]|ㅇ|○|□)"
)
_MAX_AGE = 120


class AgeEvidence(NamedTuple):
    """fits: the age condition includes the user (None when the text has none).

    certain: the condition clearly applies to the applicant, so a False result
    may hide the service. cue: the source text to show the user.
    """

    fits: bool | None
    certain: bool
    cue: str | None


def _clause(text: str, start: int, end: int) -> tuple[str, str]:
    """Return the clause text before and after one age expression."""
    left = 0
    for boundary in _CLAUSE_BOUNDARY.finditer(text, 0, start):
        left = boundary.end()
    right = len(text)
    if (boundary := _CLAUSE_BOUNDARY.search(text, end)) is not None:
        right = boundary.start()
    return text[left:start], text[end:right]


def _cues(text: str):
    """Yield (start, end, low, high) for each age expression, inclusive bounds."""
    for band in _AGE_BAND.finditer(text):
        low, high = int(band[1]), int(band[2])
        if band[3] == "미만":
            high -= 1
        if 0 <= low <= high <= _MAX_AGE:
            yield band.start(), band.end(), low, high
    rest = _AGE_BAND.sub(lambda band: " " * len(band[0]), text)
    for bound in _AGE_BOUND.finditer(rest):
        number = int(bound[1])
        if not 0 <= number <= _MAX_AGE:
            continue
        low, high = {
            "이상": (number, _MAX_AGE),
            "초과": (number + 1, _MAX_AGE),
            "이하": (0, number),
            "미만": (0, number - 1),
        }[bound[2]]
        yield bound.start(), bound.end(), low, high


def _conditions(text: str, title: str) -> list[tuple[int, int, bool, str]]:
    """(low, high, clear, cue) for each age expression in the target text.

    clear: nothing around the expression suggests it is another person's age,
    one target among several, or an exclusion.
    """
    several_targets = (
        len(_ENUMERATION.findall(text)) >= 2 or len(_TARGET_HEADING.findall(text)) >= 2
    )
    care_title = _CARE_TITLE.search(title) is not None
    conditions = []
    for start, end, low, high in sorted(_cues(text)):
        before, after = _clause(text, start, end)
        clause = before + after
        clear = not (
            several_targets
            or care_title
            or _OTHER_PERSON.search(clause)
            or _EXCLUSION.search(after)
            or len(_LIST_SEPARATOR.findall(clause)) >= 2
        )
        conditions.append((low, high, clear, text[start:end].strip()))
    return conditions


def age_expressions(text: str):
    """(start, end, low, high) for each age expression in text, bounds inclusive."""
    return _cues(text)


def needs_reading(target: str | None, title: str) -> bool:
    """True when read_age is unsure for at least one age.

    That is an age that may belong to someone else or to one of several targets,
    or clear conditions with different ranges (65세 이상 … 80세 이상 is unsure
    at 70). These texts are left to an admin-approved reading
    (services.welfare_age_reading).
    """
    conditions = _conditions(target or "", title)
    return bool(conditions) and (
        not all(clear for _, _, clear, _ in conditions)
        or len({(low, high) for low, high, _, _ in conditions}) > 1
    )


def unsure_ages(target: str | None, title: str, ages) -> list[int]:
    """The ages for which read_age(target, title, age) is not certain."""
    text = target or ""
    conditions = _conditions(text, title)
    if not conditions:
        return [] if _ANY_AGE.search(text) else list(ages)
    if not all(clear for _, _, clear, _ in conditions):
        return list(ages)
    return [
        age
        for age in ages
        if len({low <= age <= high for low, high, _, _ in conditions}) > 1
    ]


def read_age(target: str | None, title: str, age: int) -> AgeEvidence:
    text = target or ""
    conditions = _conditions(text, title)
    if not conditions:
        if _ANY_AGE.search(text):
            return AgeEvidence(True, True, _ANY_AGE.search(text)[0])
        return AgeEvidence(None, False, None)

    verdicts = [
        (low <= age <= high, clear, cue) for low, high, clear, cue in conditions
    ]
    fits = {fit for fit, _, _ in verdicts}
    certain = all(clear for _, clear, _ in verdicts) and len(fits) == 1
    if certain:
        return AgeEvidence(fits.pop(), True, verdicts[0][2])
    # Prefer a cue that includes the user, so the note explains why it is shown.
    cue = next((cue for fit, _, cue in verdicts if fit), verdicts[0][2])
    return AgeEvidence(True in fits, False, cue)
