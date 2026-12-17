from app.schemas.inventory import InventoryCandidate
from typing import Literal

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):

    message: str = Field(
        min_length=1,
        max_length=2000
    )

    source: Literal[
        "text",
        "voice"
    ] = "text"

class ChatAction(BaseModel):

    type: Literal[
        "AWAIT_PAYMENT_CONFIRMATION",
        "INITIATE_PAYMENT",
        "UPLOAD_PRESCRIPTION"
    ]

    cart_id: int = Field(gt=0)

    product_id: int | None = Field(
        default=None,
        gt=0
    )

class ChatCandidate(InventoryCandidate):
    select_command: str


class ChatResponse(BaseModel):
    candidates: list[ChatCandidate] = Field(default_factory=list)

    response: str

    intent: str | None = None

    stage: str | None = None

    action: ChatAction | None = None