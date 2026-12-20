from enum import StrEnum
from typing import NamedTuple


class Action(StrEnum):
    READY_FOR_REVALIDATION = "ready_for_revalidation"
    ROUTE_TO_RECEIVING = "route_to_receiving"
    HOLD_FOR_REVIEW = "hold_for_review"


class QuantityAssessment(NamedTuple):
    action: Action
    # Units receiving still owes. Zero on HOLD_FOR_REVIEW: nothing is
    # outstanding there, the invoice asks for more than the order allows.
    shortfall: int


def assess_quantity(
    billed_units: int, ordered_units: int, received_units: int
) -> QuantityAssessment:
    """Decide the next action for one invoice line from posted quantities."""
    if min(billed_units, ordered_units, received_units) < 0:
        raise ValueError(
            f"negative quantity: billed={billed_units} "
            f"ordered={ordered_units} received={received_units}"
        )
    shortfall = max(0, billed_units - received_units)
    # Over-billing outranks a shortfall: asking receiving to find units that
    # were never ordered sends the case to the wrong team.
    if billed_units > ordered_units:
        return QuantityAssessment(Action.HOLD_FOR_REVIEW, 0)
    if shortfall:
        return QuantityAssessment(Action.ROUTE_TO_RECEIVING, shortfall)
    return QuantityAssessment(Action.READY_FOR_REVALIDATION, 0)
