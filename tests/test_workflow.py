import pytest

import store
import workflow
from matching import Action

CASE = "CASE-1"


def seed_held_case(
    db, *, billed_units: int = 10, ordered_units: int = 10, first_receipt: int = 6
) -> None:
    """One held invoice: ten units billed and ordered, six posted."""
    store.init_db(db)
    db.execute(
        "INSERT INTO purchase_order_lines VALUES (?, ?)", ("PO-1", ordered_units)
    )
    db.execute(
        "INSERT INTO invoice_lines VALUES (?, ?, ?)", ("INV-1", "PO-1", billed_units)
    )
    db.execute(
        "INSERT INTO receipts (receipt_id, po_line_id, received_units) "
        "VALUES (?, ?, ?)",
        ("GR-1", "PO-1", first_receipt),
    )
    db.execute(
        "INSERT INTO cases (case_id, invoice_line_id, status) VALUES (?, ?, 'on_hold')",
        (CASE, "INV-1"),
    )
    db.executemany(
        "INSERT INTO reviewers VALUES (?, ?)",
        [("ap-lead", "approver"), ("ap-analyst", "analyst")],
    )


def post_second_receipt(db, units: int = 4) -> None:
    db.execute(
        "INSERT INTO receipts (receipt_id, po_line_id, received_units) "
        "VALUES (?, ?, ?)",
        ("GR-2", "PO-1", units),
    )


def case_status(db) -> str:
    return store.load_case_evidence(db, CASE).status


def case_revision(db) -> int:
    return db.execute(
        "SELECT revision FROM cases WHERE case_id = ?", (CASE,)
    ).fetchone()["revision"]


@pytest.fixture
def db_path(tmp_path):
    return str(tmp_path / "cases.sqlite")


@pytest.fixture
def db(db_path):
    connection = store.open_db(db_path)
    seed_held_case(connection)
    yield connection
    connection.close()


def test_investigation_routes_a_short_delivery_to_receiving(db):
    proposal = workflow.investigate_case(db, CASE, proposal_id="P-1")

    assert proposal.action == Action.ROUTE_TO_RECEIVING
    assert proposal.shortfall == 4
    assert "4 of 10 billed units" in proposal.reason
    assert store.load_proposal(db, "P-1") == proposal
    assert case_status(db) == "on_hold"


def test_a_receipt_posted_during_review_blocks_approval(db):
    workflow.investigate_case(db, CASE, proposal_id="P-1")
    post_second_receipt(db)

    with pytest.raises(workflow.StaleProposal):
        workflow.approve_proposal(db, "P-1", "ap-lead")

    assert store.load_case_update(db, "P-1") is None
    assert case_status(db) == "on_hold"

    fresh = workflow.investigate_case(db, CASE, proposal_id="P-2")
    assert fresh.action == Action.READY_FOR_REVALIDATION
    assert fresh.shortfall == 0


def test_a_pending_proposal_survives_reopening_the_database(db, db_path):
    workflow.investigate_case(db, CASE, proposal_id="P-1")
    db.close()

    reopened = store.open_db(db_path)
    try:
        update = workflow.approve_proposal(reopened, "P-1", "ap-lead")
        assert update.new_status == "with_receiving"
        assert case_status(reopened) == "with_receiving"
    finally:
        reopened.close()


def test_retrying_an_approval_leaves_one_case_update(db):
    workflow.investigate_case(db, CASE, proposal_id="P-1")
    first = workflow.approve_proposal(db, "P-1", "ap-lead")

    # The caller never saw that reply, so it sends the same approval again.
    again = workflow.approve_proposal(db, "P-1", "ap-lead")

    assert again == first
    committed = db.execute("SELECT COUNT(*) AS n FROM case_updates").fetchone()["n"]
    assert committed == 1
    # One bump, not two: the case moved exactly once.
    assert case_revision(db) == 2


def test_an_analyst_cannot_commit_an_update(db):
    workflow.investigate_case(db, CASE, proposal_id="P-1")

    with pytest.raises(workflow.PermissionDenied):
        workflow.approve_proposal(db, "P-1", "ap-analyst")

    assert store.load_case_update(db, "P-1") is None
    assert case_status(db) == "on_hold"


def test_an_unknown_reviewer_cannot_commit_an_update(db):
    workflow.investigate_case(db, CASE, proposal_id="P-1")

    with pytest.raises(workflow.PermissionDenied):
        workflow.approve_proposal(db, "P-1", "nobody")

    assert store.load_case_update(db, "P-1") is None
    assert case_status(db) == "on_hold"


def test_a_resolved_case_is_not_investigated_again(db):
    workflow.investigate_case(db, CASE, proposal_id="P-1")
    workflow.approve_proposal(db, "P-1", "ap-lead")

    with pytest.raises(workflow.CaseNotOnHold):
        workflow.investigate_case(db, CASE, proposal_id="P-2")


def test_an_unknown_case_is_refused(db):
    with pytest.raises(workflow.UnknownCase):
        workflow.investigate_case(db, "CASE-404")


def test_approving_one_proposal_invalidates_another_on_the_same_case(db):
    # Two proposals written while the case was on hold. Approving either one
    # moves the case, so the other must go back for a fresh decision even
    # though no receipt or invoice line changed.
    workflow.investigate_case(db, CASE, proposal_id="P-1")
    workflow.investigate_case(db, CASE, proposal_id="P-2")
    workflow.approve_proposal(db, "P-1", "ap-lead")

    with pytest.raises(workflow.StaleProposal):
        workflow.approve_proposal(db, "P-2", "ap-lead")

    assert store.load_case_update(db, "P-2") is None
    assert case_revision(db) == 2
