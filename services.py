"""
services.py
-----------
This is where the actual business rules from the assignment live.

Classes:
  AdvancePayoutService    -> Q1, rule 1 (10% advance payout, idempotent)
  ReconciliationService   -> Q1, rule 2 (final payout calculation)
  WithdrawalService       -> Q1, rule 3 (one withdrawal / 24 hours)
  PayoutRecoveryService   -> Q2 (credit back failed/cancelled/rejected payouts)
"""

from datetime import datetime, timedelta

from models import (
    Sale,
    SaleStatus,
    Transaction,
    TransactionType,
    TransactionStatus,
    WithdrawalRequest,
    new_id,
)
from storage import InMemoryDB


ADVANCE_PAYOUT_PERCENTAGE = 0.10
WITHDRAWAL_COOLDOWN_HOURS = 24


class AdvancePayoutService:
    """Handles Business Rule 1: Advance Payout."""

    def __init__(self, db: InMemoryDB):
        self.db = db

    def run_advance_payout_job(self, user_id: str | None = None) -> list[Transaction]:
        """
        Scans all PENDING sales that have not yet received an advance and
        pays out 10% of the earning for each.

        Idempotency: this is safe to run multiple times (e.g. a cron job
        that fires twice, or is retried after a crash) because every sale
        carries an `advance_given` flag. Once that flag is set we never
        touch the sale again in this method, so a sale can never be
        advanced twice.
        """
        created_transactions = []

        # Group per user so that we create ONE transaction per user per run,
        # matching the example in the PDF where 3 pending sales produced a
        # single advance payout of the total 10%.
        eligible_sales_by_user: dict[str, list[Sale]] = {}
        for sale in self.db.pending_sales_without_advance(user_id):
            eligible_sales_by_user.setdefault(sale.user_id, []).append(sale)

        for uid, sales in eligible_sales_by_user.items():
            user = self.db.get_or_create_user(uid)
            total_advance = 0.0
            sale_ids = []

            for sale in sales:
                advance = round(sale.earning * ADVANCE_PAYOUT_PERCENTAGE, 2)
                sale.advance_paid = advance
                sale.advance_given = True  # guard: never advance this sale again
                total_advance += advance
                sale_ids.append(sale.sale_id)

            if total_advance <= 0:
                continue

            user.withdrawable_balance += total_advance

            txn = Transaction(
                transaction_id=new_id("txn"),
                user_id=uid,
                amount=round(total_advance, 2),
                type=TransactionType.ADVANCE.value,
                status=TransactionStatus.SUCCESS.value,
                related_sale_ids=sale_ids,
            )
            self.db.add_transaction(txn)
            created_transactions.append(txn)

        return created_transactions


class ReconciliationService:
    """Handles Business Rule 2: Final Payout Calculation."""

    def __init__(self, db: InMemoryDB):
        self.db = db

    def reconcile_sale(self, sale_id: str, new_status: str) -> Transaction:
        """
        Moves a sale from pending -> approved/rejected and settles the
        difference between what was already advanced and what is actually
        owed.

          Approved sale : final_payout = earning - advance_paid   (can be paid more)
          Rejected sale : final_payout = -advance_paid            (advance clawed back)

        A sale can only be reconciled once (guarded by `reconciled` flag) --
        reconciling twice would double count the adjustment.
        """
        sale = self.db.get_sale(sale_id)
        if sale is None:
            raise ValueError(f"Sale {sale_id} not found")
        if new_status not in (SaleStatus.APPROVED.value, SaleStatus.REJECTED.value):
            raise ValueError("new_status must be 'approved' or 'rejected'")
        if sale.reconciled:
            raise ValueError(f"Sale {sale_id} has already been reconciled")

        if new_status == SaleStatus.APPROVED.value:
            adjustment = round(sale.earning - sale.advance_paid, 2)
        else:  # rejected
            adjustment = round(-sale.advance_paid, 2)

        sale.status = new_status
        sale.reconciled = True
        sale.reconciled_at = datetime.utcnow()

        user = self.db.get_or_create_user(sale.user_id)
        user.withdrawable_balance += adjustment

        txn = Transaction(
            transaction_id=new_id("txn"),
            user_id=sale.user_id,
            amount=adjustment,
            type=TransactionType.FINAL_SETTLEMENT.value,
            status=TransactionStatus.SUCCESS.value,
            related_sale_ids=[sale.sale_id],
        )
        self.db.add_transaction(txn)
        return txn


class WithdrawalService:
    """Handles Business Rule 3: Withdrawal Restrictions."""

    def __init__(self, db: InMemoryDB):
        self.db = db

    def request_withdrawal(self, user_id: str, amount: float) -> WithdrawalRequest:
        user = self.db.get_or_create_user(user_id)

        if amount <= 0:
            raise ValueError("Withdrawal amount must be positive")
        if amount > user.withdrawable_balance:
            raise ValueError("Insufficient withdrawable balance")

        if user.last_withdrawal_at is not None:
            elapsed = datetime.utcnow() - user.last_withdrawal_at
            if elapsed < timedelta(hours=WITHDRAWAL_COOLDOWN_HOURS):
                remaining = timedelta(hours=WITHDRAWAL_COOLDOWN_HOURS) - elapsed
                raise PermissionError(
                    f"Only one withdrawal allowed every 24 hours. "
                    f"Try again in {remaining}."
                )

        # Money leaves the withdrawable balance the moment a withdrawal is
        # initiated (it is "in flight" to the bank/payment gateway).
        user.withdrawable_balance -= amount
        user.last_withdrawal_at = datetime.utcnow()

        txn = Transaction(
            transaction_id=new_id("txn"),
            user_id=user_id,
            amount=-amount,
            type=TransactionType.WITHDRAWAL.value,
            status=TransactionStatus.PROCESSING.value,
        )
        self.db.add_transaction(txn)

        request = WithdrawalRequest(
            request_id=new_id("wd"),
            user_id=user_id,
            amount=amount,
            status=TransactionStatus.PROCESSING.value,
            transaction_id=txn.transaction_id,
        )
        self.db.add_withdrawal_request(request)
        return request


class PayoutRecoveryService:
    """
    Handles Question 2: Failed Payout Recovery.

    A withdrawal that was PROCESSING can later come back from the payment
    gateway/bank as CANCELLED, REJECTED, or FAILED. When that happens we
    must:
      1. Credit the amount back into the user's withdrawable balance.
      2. Let the user immediately try to withdraw again (i.e. do not make
         them wait out the remaining 24-hour cooldown for a withdrawal that
         never actually happened).
    """

    def __init__(self, db: InMemoryDB):
        self.db = db

    def mark_withdrawal_outcome(self, request_id: str, outcome: str) -> WithdrawalRequest:
        if outcome not in (
            TransactionStatus.SUCCESS.value,
            TransactionStatus.FAILED.value,
            TransactionStatus.CANCELLED.value,
            TransactionStatus.REJECTED.value,
        ):
            raise ValueError("Invalid outcome")

        request = self.db.get_withdrawal_request(request_id)
        if request is None:
            raise ValueError(f"Withdrawal request {request_id} not found")
        if request.status != TransactionStatus.PROCESSING.value:
            raise ValueError("This withdrawal has already been finalized")

        request.status = outcome
        txn = self.db.get_transaction(request.transaction_id)
        txn.status = outcome

        if outcome == TransactionStatus.SUCCESS.value:
            # Money has genuinely left the system -- nothing to reverse.
            return request

        # outcome is failed / cancelled / rejected -> reverse the debit.
        user = self.db.get_or_create_user(request.user_id)
        user.withdrawable_balance += request.amount

        # Design decision: clear the cooldown timestamp so the user can
        # retry immediately instead of waiting out 24h for a withdrawal
        # that never actually succeeded. See README "Design Decisions".
        user.last_withdrawal_at = None

        reversal_txn = Transaction(
            transaction_id=new_id("txn"),
            user_id=request.user_id,
            amount=request.amount,
            type=TransactionType.WITHDRAWAL.value,
            status="reversed",
            related_sale_ids=[],
        )
        self.db.add_transaction(reversal_txn)
        return request
