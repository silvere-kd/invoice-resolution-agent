"""The two service operations: investigate a held case, approve a proposal.

Deterministic code owns matching, the permission check and the write. A model
will later choose which evidence to gather, through these same operations.
"""

import sqlite3
import uuid

import store
from matching import Action, assess_quantity

NEW_STATUS = {
    Action.READY_FOR_REVALIDATION: "ready_for_revalidation",
    Action.ROUTE_TO_RECEIVING: "with_receiving",
    Action.HOLD_FOR_REVIEW: "under_review",
}

APPROVER_ROLES = frozenset({"approver"})


class WorkflowError(Exception):
    """Base class, so a caller can catch every refusal from this module."""


class UnknownCase(WorkflowError):
    pass


class UnknownProposal(WorkflowError):
    pass


class CaseNotOnHold(WorkflowError):
    pass


class PermissionDenied(WorkflowError):
    pass


class StaleProposal(WorkflowError):
    """The evidence moved after the proposal was written."""


def investigate_case(
    db: sqlite3.Connection, case_id: str, proposal_id: str | None = None
) -> store.Proposal:
    """Assess a held case and persist a proposal for review."""
    evidence = store.load_case_evidence(db, case_id)
    if evidence is None:
        raise UnknownCase(case_id)
    if evidence.status != "on_hold":
        raise CaseNotOnHold(f"{case_id} is {evidence.status}")

    assessment = assess_quantity(
        billed_units=evidence.billed_units,
        ordered_units=evidence.ordered_units,
        received_units=evidence.received_units,
    )
    proposal = store.Proposal(
        proposal_id=proposal_id or uuid.uuid4().hex,
        case_id=case_id,
        action=str(assessment.action),
        reason=_reason(evidence, assessment),
        shortfall=assessment.shortfall,
        evidence_json=store.evidence_snapshot(evidence),
    )
    db.execute("BEGIN IMMEDIATE")
    try:
        store.insert_proposal(db, proposal)
        db.execute("COMMIT")
    except Exception:
        db.execute("ROLLBACK")
        raise
    return proposal


def approve_proposal(
    db: sqlite3.Connection, proposal_id: str, reviewer_id: str
) -> store.CaseUpdate:
    """Commit the exact proposed update, once, for an authorised reviewer."""
    db.execute("BEGIN IMMEDIATE")
    try:
        # Read the role inside the transaction: a reviewer whose authority was
        # revoked after the proposal was written must not still commit it.
        role = store.reviewer_role(db, reviewer_id)
        if role not in APPROVER_ROLES:
            raise PermissionDenied(f"{reviewer_id} has role {role!r}")

        # The first write may have landed while the caller lost the reply.
        # Return what was committed rather than writing a second update.
        committed = store.load_case_update(db, proposal_id)
        if committed is not None:
            db.execute("COMMIT")
            return committed

        proposal = store.load_proposal(db, proposal_id)
        if proposal is None:
            raise UnknownProposal(proposal_id)
        evidence = store.load_case_evidence(db, proposal.case_id)
        if evidence is None:
            raise UnknownCase(proposal.case_id)
        if store.evidence_snapshot(evidence) != proposal.evidence_json:
            raise StaleProposal(
                f"{proposal_id} was written against evidence that has changed; "
                f"investigate {proposal.case_id} again"
            )

        update = store.commit_case_update(
            db, proposal, reviewer_id, NEW_STATUS[Action(proposal.action)]
        )
        db.execute("COMMIT")
        return update
    except Exception:
        db.execute("ROLLBACK")
        raise


def _reason(evidence: store.CaseEvidence, assessment) -> str:
    if assessment.action is Action.HOLD_FOR_REVIEW:
        return (
            f"billed {evidence.billed_units} units against an order of "
            f"{evidence.ordered_units} on {evidence.po_line_id}"
        )
    if assessment.action is Action.ROUTE_TO_RECEIVING:
        return (
            f"{assessment.shortfall} of {evidence.billed_units} billed units "
            f"not posted against {evidence.po_line_id}"
        )
    return f"all {evidence.billed_units} billed units posted against {evidence.po_line_id}"
