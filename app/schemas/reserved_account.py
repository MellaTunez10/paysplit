from pydantic import BaseModel, ConfigDict, Field


class ReservedAccountCreateRequest(BaseModel):
    identity_number: str = Field(
        min_length=11,
        max_length=11,
        pattern=r"^\d{11}$",
    )


class ReservedBankAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    bank_code: str
    bank_name: str
    account_number: str
    account_name: str


class ReservedAccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    account_reference: str
    reservation_reference: str
    status: str
    accounts: list[ReservedBankAccountResponse]
