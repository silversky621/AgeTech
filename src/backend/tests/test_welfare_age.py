"""Age rules for welfare recommendations, checked against real target texts.

Each case is an excerpt of a collected service's target text. A service the user
may be eligible for must never be hidden; only a clear applicant age that does
not match may hide one.
"""

import pytest

from app.services.welfare_age import needs_reading, read_age, unsure_ages

HIDE, NOTE, SHOW = "hide", "note", "show"


def outcome(title: str, target: str, age: int) -> str:
    rule = read_age(target, title, age)
    if rule.certain:
        return SHOW if rule.fits else HIDE
    return NOTE if rule.cue else SHOW


CASES = [
    # Ages of someone else: a child, or the elder a family member cares for.
    (
        "장기요양 본인부담금 감경",
        "건강보험 본인부담액 경감 인정을 받은 자\n* 공단에 등록된 희귀난치성질환자, "
        "중증질환자, 만성질환자 또는 18세 미만 아동의 소득인정액이 기준 중위소득의 "
        "100분의 50이하인 경우 자격부여",
        {70: NOTE},
    ),
    (
        "한부모가족 지원 활성화",
        "1) 지원대상 : - 한부모가족(모자,부자,조손) 및 청소년한부모 가족의 모/(외)조모 "
        "또는 (외)조부와 만18세 미만 의 자녀/손자녀로 이루어진 저소득가정",
        {70: NOTE},
    ),
    (
        "어르신봉양수당 지원",
        "예산군에 주소를 두고 80세 이상 어르신을 한 건물 내에서 모시며 생활하는 "
        "가정의 세대주나 가족대표에게 봉양수당을 지급합니다.",
        {70: NOTE, 85: NOTE},
    ),
    (
        "효행장려금 지급",
        "100세 이상의 부모 등을 실질적으로 부양하면서, 신청일 현재 서대문구에 "
        "1년 이상 주민등록을 두고 거주하는 사람",
        {70: NOTE},
    ),
    (
        "노부모 모시는 가정 효도수당 지원",
        "만90세 이상의 노부모를 모시는 부양의무자(직계비속 또는 직계비속의 배우자)",
        {70: NOTE},
    ),
    # One age among several target groups or sub-programs.
    (
        "대구 중구 통합돌봄 사업",
        "우선관리대상자 : 장기요양재가급여자, 장기요양등급외자, 장기요양판정대기자 및 "
        "기각각하자, 노인맞춤돌봄, 퇴원환자, 65세미만 심한장애인",
        {70: NOTE},
    ),
    (
        "저소득층 명절위문",
        "지원대상 : 밀양시에 주소를 둔 기초생활수급자(생계,의료), 한부모가족, "
        "100세이상 노인, 소년소녀가장",
        {70: NOTE},
    ),
    (
        "저소득노인지원",
        "* 거동불편 재가노인 식사배달 : 175명* 무의탁노인 건강음료배달: 노인돌봄기본서비스 "
        "대상자 1,000명* 생신케이크 전달 대상: 80세 이상 기초수급 독거노인* 무료급식 : "
        "기초수급자, 차상위계층 및 식사를 거를 우려가 있는 노인",
        {70: NOTE},
    ),
    (
        "재가노인 지원운영",
        "1) 저소득 독거노인 간병비 지원 - 수급자 또는 차상위노인 중 간병인을 필요로 하는 "
        "자2) 장수노인활동비 지원 - 옹진군 관내 1년 이상 거주하면서 80세 이상자 "
        "※ 2022년도부터 신규신청 불가3) 효행수당 지원 - 관내거주자 중 3대가 함께 거주",
        {70: NOTE},
    ),
    (
        "장애인활동지원 추가지원사업",
        "아래 조건 모두 충족1. 중증장애인 활동지원 추가 : 생계·의료급여수급자, "
        "차상위계층3. 장애인한부모가정 지원 : 한부모가정이며 19세 미만 아동을 양육중인 "
        "장애인4. 발달장애인주간활동서비스 추가지원 : 도내 발달장애인",
        {70: NOTE},
    ),
    (
        "암환자의료비지원",
        "소아 암환자 의료비 지원 대상자는 다음과 같습니다.\n(대상자) 건강보험 의료급여"
        "(당연선정), 만18세 미만 연속\n(지원암종) 전체암종\n성인 암환자 의료비 지원 "
        "내용은 다음과 같습니다.\n(대상자) 의료급여수급권자 당연선정",
        {70: NOTE},
    ),
    (
        "인플루엔자 예방접종 지원사업",
        "- 사업대상: 접종 완료하지 않은 자 - 지원기준가. 관내 완도군에 주민등록을 두고 "
        "있는 만 60~64세 군민나. 장애인복지법에 따라 등록된 장애인다. 국가유공자",
        {60: NOTE, 70: NOTE},
    ),
    # Ages inside an exclusion.
    (
        "저소득주민 지원 융자사업",
        "- 영월군에 6개월 이상 계속 거주 중인 무주택 세대주\n- 기초생활수급자 및 "
        "차상위계층\n*만35세 미만 단독 세대주 제외",
        {70: NOTE},
    ),
    (
        "예술활동준비금 지원",
        "중위소득 120% 이내인 예술인에게 지원합니다.\n만 19세 미만, 격년제 예술활동준비금 "
        "지원사업 운영에 따른 전년도 사업 수혜 예술인 등은 참여가 불가합니다.",
        {70: NOTE},
    ),
    # Clear applicant ages.
    ("장수축하금 지급사업", "만 100세 이상 노인", {70: HIDE, 100: SHOW}),
    (
        "장애인취업성공패키지",
        "취업을 희망하는 만 18세 이상∼69세 이하 장애인",
        {69: SHOW, 70: HIDE},
    ),
    (
        "장애인스포츠강좌이용권 지원",
        "5세~69세 등록 장애인을 지원합니다.",
        {65: SHOW, 70: HIDE},
    ),
    (
        "인플루엔자예방접종사업",
        "강화군에 주민등록을 둔 15세~64세",
        {60: SHOW, 70: HIDE},
    ),
    (
        "만61~64세 고혈압당뇨병등록환자 치료비 지원",
        "하남시 거주 만 61-64세 고혈압·당뇨병 등록환자",
        {60: HIDE, 62: SHOW, 70: HIDE},
    ),
    (
        "공공근로사업(보조)",
        "공공근로일자리 : 신청일 현재 만 18세 ~ 65세미만으로 참여자격을 갖춘 구직등록자",
        {64: SHOW, 65: HIDE},
    ),
    (
        "노인 목욕비 및 이미용비 지원",
        "무안군에 한 달 이상 주민등록을 두고 거주하는 75세 이상 노인",
        {70: HIDE, 75: SHOW, 80: SHOW},
    ),
    (
        "보훈대상자 생계지원금 지급",
        "아래 대상 중 80세 이상으로서 생활이 곤란한 사람을 지원합니다.\n참전유공자 본인",
        {70: HIDE, 80: SHOW},
    ),
    ("어르신 교통 지원", "만 65세 이상", {60: HIDE, 65: SHOW}),
    (
        "화성시 무상교통 사업",
        "- 6~23세 이하 및 65세 이상 화성시민",
        {20: NOTE, 60: HIDE, 70: NOTE},
    ),
    ("주민 상담", "전 연령", {20: SHOW, 70: SHOW}),
    ("일반 안내", "소득과 거주 조건을 확인하세요", {70: SHOW}),
]


@pytest.mark.parametrize(
    ("title", "target", "age", "expected"),
    [
        pytest.param(title, target, age, expected, id=f"{title}-{age}")
        for title, target, ages in CASES
        for age, expected in ages.items()
    ],
)
def test_age_rule_on_real_target_texts(title, target, age, expected):
    assert outcome(title, target, age) == expected


def test_no_case_hides_a_service_the_user_may_receive():
    # Every case outside a clear applicant age must stay visible.
    hidden = [
        (title, age)
        for title, target, ages in CASES
        for age, expected in ages.items()
        if expected != HIDE and outcome(title, target, age) == HIDE
    ]
    assert hidden == []


def test_note_names_the_age_that_includes_the_user():
    rule = read_age("- 6~23세 이하 및 65세 이상 화성시민", "화성시 무상교통 사업", 70)
    assert (rule.fits, rule.certain, rule.cue) == (True, False, "65세 이상")


def test_unclear_texts_are_exactly_those_read_age_is_unsure_of():
    ages = range(121)
    for title, target, _ in CASES:
        unsure = [age for age in ages if not read_age(target, title, age).certain]
        assert unsure_ages(target, title, ages) == unsure, title
        cue = any(read_age(target, title, age).cue for age in ages)
        assert needs_reading(target, title) == (bool(unsure) and cue), title
    # Two clear conditions with different ranges are unsure only between them.
    target = "만 65세 이상 및 80세 이상 노인"
    assert unsure_ages(target, "교통 지원", [60, 70, 85]) == [70]
    assert needs_reading(target, "교통 지원") is True
    assert needs_reading("만 65세 이상", "교통 지원") is False
