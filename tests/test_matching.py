import pytest

from matching import Action, assess_quantity


def test_short_delivery_routes_to_receiving():
    assert assess_quantity(
        billed_units=10, ordered_units=10, received_units=6
    ) == (Action.ROUTE_TO_RECEIVING, 4)


def test_full_delivery_is_ready_for_revalidation():
    assert assess_quantity(
        billed_units=10, ordered_units=10, received_units=10
    ) == (Action.READY_FOR_REVALIDATION, 0)


def test_over_billing_holds_for_review():
    # Receiving owes nothing here: all ten ordered units arrived and the
    # supplier billed for twelve.
    assert assess_quantity(
        billed_units=12, ordered_units=10, received_units=10
    ) == (Action.HOLD_FOR_REVIEW, 0)


def test_over_billing_outranks_a_shortfall():
    # Both faults at once. The case must not go to receiving to chase units
    # that were never ordered.
    assert assess_quantity(
        billed_units=12, ordered_units=10, received_units=6
    ) == (Action.HOLD_FOR_REVIEW, 0)


def test_over_delivery_is_ready_for_revalidation():
    # The supplier billed within the order and delivered more than it billed.
    # An excess delivery is receiving's problem, not a reason to hold payment.
    assert assess_quantity(
        billed_units=10, ordered_units=10, received_units=12
    ) == (Action.READY_FOR_REVALIDATION, 0)


@pytest.mark.parametrize(
    ("billed", "ordered", "received"),
    [(-1, 10, 10), (10, -1, 10), (10, 10, -1)],
)
def test_negative_quantity_raises(billed: int, ordered: int, received: int):
    with pytest.raises(ValueError, match="negative quantity"):
        assess_quantity(
            billed_units=billed, ordered_units=ordered, received_units=received
        )
