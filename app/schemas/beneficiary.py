from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class BeneficiaryCreateRequest(BaseModel):
    account_number: str = Field(
        min_length=10,
        max_length=10,
        pattern=r"^\d{10}$",
    )
    bank_code: str = Field(
        min_length=1,
        max_length=10,
    )


class BeneficiaryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account_number: str
    account_name: str
    bank_code: str
    bank_name: str
    status: str
