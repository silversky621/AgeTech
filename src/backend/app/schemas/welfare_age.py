from typing import Literal
from uuid import UUID

from pydantic import AwareDatetime, Field

from app.schemas.catalog import ContractModel, PageQuery

WelfareAgeReview = Literal["pending", "approved", "rejected"]


class WelfareAgeQuery(PageQuery):
    # unusable: the reading failed or did not pass the automatic checks.
    state: Literal["pending", "approved", "rejected", "unusable"] = "pending"
    hides_only: bool = False


class WelfareAgeGroup(ContractModel):
    evidence: list[str]
    applicant_min_age: int | None
    applicant_max_age: int | None
    other_person_age: str | None
    other_conditions: str | None


class AgeRange(ContractModel):
    start: int
    end: int


class WelfareAgeItem(ContractModel):
    id: UUID
    version: int
    title: str
    target_text: str
    # Published services with this title and target text.
    services: int
    groups: list[WelfareAgeGroup] | None
    problems: list[str]
    error: str | None
    model: str | None
    reader_version: str
    read_at: AwareDatetime
    review_status: WelfareAgeReview
    reviewed_at: AwareDatetime | None
    # Ages 50–100 for which an approval hides the service from recommendations.
    hidden_ages: list[AgeRange]


class WelfareAgeCommand(ContractModel):
    expected_version: int = Field(ge=1)
    status: WelfareAgeReview
