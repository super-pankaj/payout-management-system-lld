"""
models.py
----------
Plain data classes (entities) for the Payout Management System.

I kept these as simple Python classes (not a real ORM) so the logic is easy
to read for someone new to system design. In a production system these would
map 1:1 to database tables (see README.md for the schema / ER diagram).
"""

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
import uuid


# ---------------------------------------------------------------------------
# Enums -> these become CHECK constraints / ENUM columns in a real DB
# ---------------------------------------------------------------------------

class SaleStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class TransactionType(str, Enum):
    ADVANCE = "advance"
    FINAL_SETTLEMENT = "final_settlement"
    WITHDRAWAL = "withdrawal"


class TransactionStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    CANCELLED = "cancelled"
    REJECTED = "rejected"
    PROCESSING = "processing"


def new_id(prefix: str) -> str:
    """Small helper to generate readable unique ids, e.g. sale_ab12cd."""
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------

@dataclass
class User:
    user_id: str
    name: str = ""
    # Money that is confirmed and safe to withdraw (advance payouts +
    # final settlements land here).
    withdrawable_balance: float = 0.0
    # Used to enforce the "one withdrawal every 24 hours" rule.
    last_withdrawal_at: datetime | None = None


@dataclass
class Sale:
    """Represents one affiliate sale/order line."""
    sale_id: str
    user_id: str
    brand: str
    earning: float
    status: str = SaleStatus.PENDING.value
    # How much advance (10%) has already been paid for THIS sale.
    advance_paid: float = 0.0
    # Guard flag: once True, this sale can never receive an advance again,
    # even if the advance-payout batch job runs multiple times.
    advance_given: bool = False
    # Guard flag: a sale can only be reconciled (approved/rejected) once.
    reconciled: bool = False
    created_at: datetime = field(default_factory=datetime.utcnow)
    reconciled_at: datetime | None = None


@dataclass
class Transaction:
    """
    An immutable ledger entry. Every rupee that moves (advance, final
    settlement, withdrawal) is recorded here. This is what makes the system
    auditable -- balances shown to the user are always derivable by summing
    transactions, which protects against silent bugs corrupting a stored
    balance.
    """
    transaction_id: str
    user_id: str
    amount: float
    type: str
    status: str = TransactionStatus.SUCCESS.value
    related_sale_ids: list[str] = field(default_factory=list)
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class WithdrawalRequest:
    request_id: str
    user_id: str
    amount: float
    status: str = TransactionStatus.PROCESSING.value
    created_at: datetime = field(default_factory=datetime.utcnow)
    transaction_id: str | None = None
