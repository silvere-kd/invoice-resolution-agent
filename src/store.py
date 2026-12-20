"""SQLite records for held invoices, proposals and committed case updates.

Every function here reads or writes rows. Policy decisions live in workflow.py,
and the transaction boundary belongs to the caller.
"""

import json
import sqlite3
from dataclasses import dataclass

SCHEMA = """
CREATE TABLE IF NOT EXISTS purchase_order_lines (
    po_line_id    TEXT PRIMARY KEY,
    ordered_units INTEGER NOT NULL CHECK (ordered_units >= 0)
);

CREATE TABLE IF NOT EXISTS invoice_lines (
    invoice_line_id TEXT PRIMARY KEY,
    po_line_id      TEXT NOT NULL REFERENCES purchase_order_lines(po_line_id),
    billed_units    INTEGER NOT NULL CHECK (billed_units >= 0)
);

CREATE TABLE IF NOT EXISTS receipts (
    receipt_id     TEXT PRIMARY KEY,
    po_line_id     TEXT NOT NULL REFERENCES purchase_order_lines(po_line_id),
    received_units INTEGER NOT NULL CHECK (received_units >= 0),
    posted         INTEGER NOT NULL DEFAULT 1 CHECK (posted IN (0, 1)),
    revision       INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS cases (
    case_id         TEXT PRIMARY KEY,
    invoice_line_id TEXT NOT NULL REFERENCES invoice_lines(invoice_line_id),
    status          TEXT NOT NULL,
    revision        INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS reviewers (
    reviewer_id TEXT PRIMARY KEY,
    role        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proposals (
    proposal_id   TEXT PRIMARY KEY,
    case_id       TEXT NOT NULL REFERENCES cases(case_id),
    action        TEXT NOT NULL,
    reason        TEXT NOT NULL,
    shortfall     INTEGER NOT NULL,
    evidence_json TEXT NOT NULL
);

-- proposal_id is the primary key, so one approved proposal can never write two
-- case updates. A retry after a lost acknowledgement reads this row instead.
CREATE TABLE IF NOT EXISTS case_updates (
    proposal_id TEXT PRIMARY KEY REFERENCES proposals(proposal_id),
    case_id     TEXT NOT NULL REFERENCES cases(case_id),
    new_status  TEXT NOT NULL,
    reviewer_id TEXT NOT NULL REFERENCES reviewers(reviewer_id)
);
"""


@dataclass(frozen=True)
class Receipt:
    receipt_id: str
    received_units: int
    revision: int


@dataclass(frozen=True)
class CaseEvidence:
    case_id: str
    case_revision: int
    status: str
    invoice_line_id: str
    billed_units: int
    po_line_id: str
    ordered_units: int
    receipts: tuple[Receipt, ...]

    @property
    def received_units(self) -> int:
        return sum(r.received_units for r in self.receipts)


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    case_id: str
    action: str
    reason: str
    shortfall: int
    evidence_json: str


@dataclass(frozen=True)
class CaseUpdate:
    proposal_id: str
    case_id: str
    new_status: str
    reviewer_id: str


def open_db(path: str) -> sqlite3.Connection:
    """Open the case database with foreign keys on and no implicit commits."""
    # isolation_level=None hands transaction control to workflow.py, which needs
    # the read of case_updates and the write to land in one BEGIN IMMEDIATE.
    db = sqlite3.connect(path, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA journal_mode = WAL")
    return db


def init_db(db: sqlite3.Connection) -> None:
    db.executescript(SCHEMA)


def evidence_snapshot(evidence: CaseEvidence) -> str:
    """Canonical JSON of everything an assessment depended on."""
    return json.dumps(
        {
            "case_revision": evidence.case_revision,
            "invoice_line": [evidence.invoice_line_id, evidence.billed_units],
            "po_line": [evidence.po_line_id, evidence.ordered_units],
            "receipts": [
                [r.receipt_id, r.revision, r.received_units]
                for r in evidence.receipts
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )


def load_case_evidence(db: sqlite3.Connection, case_id: str) -> CaseEvidence | None:
    row = db.execute(
        """
        SELECT c.case_id, c.status, c.revision AS case_revision,
               i.invoice_line_id, i.billed_units,
               p.po_line_id, p.ordered_units
          FROM cases c
          JOIN invoice_lines i ON i.invoice_line_id = c.invoice_line_id
          JOIN purchase_order_lines p ON p.po_line_id = i.po_line_id
         WHERE c.case_id = ?
        """,
        (case_id,),
    ).fetchone()
    if row is None:
        return None
    # Every posted receipt on the line, not only the ones an investigation
    # happened to look at. A receipt posted later has to change the snapshot,
    # or a pending proposal would be approved against evidence that moved.
    receipts = tuple(
        Receipt(r["receipt_id"], r["received_units"], r["revision"])
        for r in db.execute(
            """
            SELECT receipt_id, received_units, revision
              FROM receipts
             WHERE po_line_id = ? AND posted = 1
             ORDER BY receipt_id
            """,
            (row["po_line_id"],),
        )
    )
    return CaseEvidence(
        case_id=row["case_id"],
        case_revision=row["case_revision"],
        status=row["status"],
        invoice_line_id=row["invoice_line_id"],
        billed_units=row["billed_units"],
        po_line_id=row["po_line_id"],
        ordered_units=row["ordered_units"],
        receipts=receipts,
    )


def reviewer_role(db: sqlite3.Connection, reviewer_id: str) -> str | None:
    row = db.execute(
        "SELECT role FROM reviewers WHERE reviewer_id = ?", (reviewer_id,)
    ).fetchone()
    return None if row is None else row["role"]


def insert_proposal(db: sqlite3.Connection, proposal: Proposal) -> None:
    db.execute(
        """
        INSERT INTO proposals
               (proposal_id, case_id, action, reason, shortfall, evidence_json)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            proposal.proposal_id,
            proposal.case_id,
            str(proposal.action),
            proposal.reason,
            proposal.shortfall,
            proposal.evidence_json,
        ),
    )


def load_proposal(db: sqlite3.Connection, proposal_id: str) -> Proposal | None:
    row = db.execute(
        "SELECT * FROM proposals WHERE proposal_id = ?", (proposal_id,)
    ).fetchone()
    return None if row is None else Proposal(**dict(row))


def load_case_update(db: sqlite3.Connection, proposal_id: str) -> CaseUpdate | None:
    row = db.execute(
        "SELECT * FROM case_updates WHERE proposal_id = ?", (proposal_id,)
    ).fetchone()
    return None if row is None else CaseUpdate(**dict(row))


def commit_case_update(
    db: sqlite3.Connection, proposal: Proposal, reviewer_id: str, new_status: str
) -> CaseUpdate:
    """Record the approval and move the case. Call inside the caller's BEGIN."""
    db.execute(
        """
        INSERT INTO case_updates (proposal_id, case_id, new_status, reviewer_id)
        VALUES (?, ?, ?, ?)
        """,
        (proposal.proposal_id, proposal.case_id, new_status, reviewer_id),
    )
    # Bumping the revision is what sends any other pending proposal on this case
    # back for a fresh decision.
    db.execute(
        "UPDATE cases SET status = ?, revision = revision + 1 WHERE case_id = ?",
        (new_status, proposal.case_id),
    )
    return CaseUpdate(proposal.proposal_id, proposal.case_id, new_status, reviewer_id)
