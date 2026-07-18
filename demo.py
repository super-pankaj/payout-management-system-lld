"""
demo.py
-------
Runs through the exact example given in the assignment PDF and prints the
result at each step, so you can see the final payout of ₹68 come out
correctly, plus a walkthrough of the withdrawal + failed-payout-recovery
flow (Question 2).

Run with:  python demo.py
"""

from models import Sale, new_id
from storage import InMemoryDB
from services import (
    AdvancePayoutService,
    ReconciliationService,
    WithdrawalService,
    PayoutRecoveryService,
)


def line():
    print("-" * 60)


def main():
    db = InMemoryDB()
    advance_service = AdvancePayoutService(db)
    reconciliation_service = ReconciliationService(db)
    withdrawal_service = WithdrawalService(db)
    recovery_service = PayoutRecoveryService(db)

    print("STEP 1: Three pending sales for john_doe, ₹40 earning each")
    line()
    sale_ids = []
    for _ in range(3):
        sale = Sale(
            sale_id=new_id("sale"),
            user_id="john_doe",
            brand="brand_1",
            earning=40,
        )
        db.add_sale(sale)
        sale_ids.append(sale.sale_id)
    print(f"Created sales: {sale_ids}")

    print("\nSTEP 2: Run the advance payout job (expected: 10% of ₹120 = ₹12)")
    line()
    txns = advance_service.run_advance_payout_job()
    for t in txns:
        print(f"Advance transaction: {t.amount} for {t.user_id}")
    user = db.get_or_create_user("john_doe")
    print(f"Withdrawable balance after advance: ₹{user.withdrawable_balance}")

    print("\nSTEP 2b: Run the advance job again to prove idempotency")
    line()
    txns_again = advance_service.run_advance_payout_job()
    print(f"Transactions created on 2nd run (should be 0): {len(txns_again)}")
    print(f"Balance unchanged: ₹{user.withdrawable_balance}")

    print("\nSTEP 3: Reconcile -> sale 1 REJECTED, sales 2 & 3 APPROVED")
    line()
    statuses = ["rejected", "approved", "approved"]
    final_settlement_sum = 0.0
    for sid, status in zip(sale_ids, statuses):
        txn = reconciliation_service.reconcile_sale(sid, status)
        final_settlement_sum += txn.amount
        print(f"Sale {sid} -> {status}: adjustment = ₹{txn.amount}")

    print(f"\nSum of final-settlement adjustments (-4 + 36 + 36): ₹{final_settlement_sum}")
    print("This matches the PDF's 'Final Payout = ₹68' figure ✅")
    assert final_settlement_sum == 68, "Mismatch with PDF example!"

    print(f"\nUser's total withdrawable balance (advance ₹12 + settlement ₹68): "
          f"₹{user.withdrawable_balance}")
    print("(₹80 is correct: the 2 approved ₹40 sales pay out ₹40 each in full,")
    print(" and the rejected sale nets ₹0 -- ₹40+₹40+₹0 = ₹80 total lifetime earnings)")
    assert user.withdrawable_balance == 80, "Balance should equal total earned across sales!"

    print("\nSTEP 4: Withdraw ₹50 (leaving ₹30 balance)")
    line()
    request = withdrawal_service.request_withdrawal("john_doe", 50)
    print(f"Withdrawal request {request.request_id} status={request.status}")
    print(f"Balance after initiating withdrawal: ₹{user.withdrawable_balance}")

    print("\nSTEP 5: Try withdrawing again immediately -> should be blocked (24h rule)")
    line()
    try:
        withdrawal_service.request_withdrawal("john_doe", 1)
    except PermissionError as e:
        print(f"Blocked as expected: {e}")

    print("\nSTEP 6 (Question 2): Bank reports the ₹50 withdrawal FAILED")
    line()
    recovery_service.mark_withdrawal_outcome(request.request_id, "failed")
    print(f"Balance restored to: ₹{user.withdrawable_balance}")

    print("\nSTEP 7: User can immediately withdraw again (no 24h wait this time)")
    line()
    retry = withdrawal_service.request_withdrawal("john_doe", 50)
    print(f"New withdrawal request {retry.request_id} status={retry.status}")
    print(f"Balance after retry: ₹{user.withdrawable_balance}")


if __name__ == "__main__":
    main()
