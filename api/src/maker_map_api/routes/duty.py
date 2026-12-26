from typing import Annotated

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

from .. import duty
from ..deps import Duty
from ..records import ShippingScope

router = APIRouter(prefix="/duty", tags=["duty"])


class DutyEstimateIn(BaseModel):
    origin_country: Annotated[str, Field(pattern="^[A-Z]{2}$")]
    destination_country: Annotated[str, Field(pattern="^[A-Z]{2}$")]
    hs_chapter: Annotated[str | None, Field(pattern="^[0-9]{2}$")] = None
    category: str | None = None
    shipping_scope: ShippingScope | None = None
    item_value: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    shipping_cost: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    currency: Annotated[str, Field(min_length=1)]


@router.get("/meta")
def duty_meta(duty_data: Duty) -> duty.DutyMeta:
    return duty.build_meta(duty_data)


@router.post("/estimate")
def estimate_duty(duty_data: Duty, body: DutyEstimateIn) -> duty.DutyEstimateResponse:
    try:
        return duty.estimate_duty(
            duty_data,
            origin_country=body.origin_country,
            destination_country=body.destination_country,
            hs_chapter=body.hs_chapter,
            category=body.category,
            shipping_scope=body.shipping_scope,
            item_value=body.item_value,
            shipping_cost=body.shipping_cost,
            currency=body.currency,
        )
    except duty.DutyInputError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=[{"path": exc.path, "message": exc.message}],
        ) from None
