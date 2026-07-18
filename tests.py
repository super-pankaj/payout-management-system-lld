"""
tests.py
--------
Unit tests covering the business rules and edge cases.

Run with:  python -m unittest tests.py -v
"""

import unittest
from datetime import datetime, timedelta

from models import Sale, new_id
from storage import InMemoryDB
from services import (
    AdvancePayoutService,
    ReconciliationService,
    WithdrawalService,
    PayoutRecoveryService,
)


class TestAdvancePayout(unittest.TestCase):
    def setUp(self):
        self.db = InMemoryDB()
        self.service = AdvancePayoutService(self.db)

    def test_advance_is_10_percent(self):
        sale = Sale(sale_id=new_id("sale"), user_id="u1", brand="b1", earning=40)
        self.db.add_sale(sale)
        self.service.run_advance_payout_job()
        self.assertEqual(sale.advance_paid, 4.0)
        self.assertEqual(self.db.get_or_create_user("u1").withdrawable_balance, 4.0)

    def test_advance_never_paid_twice(self):
        """Running the job twice must not double-pay the same sale."""
        sale = Sale(sale_id=new_id("sale"), user_id="u1", brand="b1", earning=100)
        self.db.add_sale(sale)
        self.service.run_advance_payout_job()
        self.service.run_advance_payout_job()
        self.service.run_advance_payout_job()
        user = self.db.get_or_create_user("u1")
        self.assertEqual(user.withdrawable_balance, 10.0)  # not 30.0

    def test_only_pending_sales_are_advanced(self):
        sale = Sale(
            sale_id=new_id("sale"), user_id="u1", brand="b1",
            earning=100, status="approved",
        )
        self.db.add_sale(sale)
        self.service.run_advance_payout_job()
        self.assertEqual(sale.advance_paid, 0.0)


class TestReconciliation(unittest.TestCase):
    def setUp(self):
        self.db = InMemoryDB()
        self.advance_service = AdvancePayoutService(self.db)
        self.reconcile_service = ReconciliationService(self.db)

    def test_approved_sale_pays_remainder(self):
        sale = Sale(sale_id=new_id("sale"), user_id="u1", brand="b1", earning=30)
        self.db.add_sale(sale)
        self.advance_service.run_advance_payout_job()  # advance = 3
        txn = self.reconcile_service.reconcile_sale(sale.sale_id, "approved")
        self.assertEqual(txn.amount, 27.0)  # 30 - 3

    def test_rejected_sale_claws_back_advance(self):
        sale = Sale(sale_id=new_id("sale"), user_id="u1", brand="b1", earning=50)
        self.db.add_sale(sale)
        self.advance_service.run_advance_payout_job()  # advance = 5
        txn = self.reconcile_service.reconcile_sale(sale.sale_id, "rejected")
        self.assertEqual(txn.amount, -5.0)

    def test_full_pdf_example(self):
        earnings = [40, 40, 40]
        sales = []
        for e in earnings:
            s = Sale(sale_id=new_id("sale"), user_id="john_doe", brand="brand_1", earning=e)
            self.db.add_sale(s)
            sales.append(s)

        self.advance_service.run_advance_payout_job()  # total advance = 12

        t1 = self.reconcile_service.reconcile_sale(sales[0].sale_id, "rejected")
        t2 = self.reconcile_service.reconcile_sale(sales[1].sale_id, "approved")
        t3 = self.reconcile_service.reconcile_sale(sales[2].sale_id, "approved")

        # The PDF's "Final Payout = ₹68" is the sum of the incremental
        # settlement adjustments made during reconciliation.
        self.assertEqual(t1.amount + t2.amount + t3.amount, 68.0)

        # The user's total lifetime withdrawable balance is advance (₹12)
        # plus that settlement (₹68) = ₹80, which equals the sum of the
        # two approved sales' full earnings (rejected sale nets ₹0).
        user = self.db.get_or_create_user("john_doe")
        self.assertEqual(user.withdrawable_balance, 80.0)

    def test_cannot_reconcile_twice(self):
        sale = Sale(sale_id=new_id("sale"), user_id="u1", brand="b1", earning=30)
        self.db.add_sale(sale)
        self.reconcile_service.reconcile_sale(sale.sale_id, "approved")
        with self.assertRaises(ValueError):
            self.reconcile_service.reconcile_sale(sale.sale_id, "approved")


class TestWithdrawal(unittest.TestCase):
    def setUp(self):
        self.db = InMemoryDB()
        self.withdrawal_service = WithdrawalService(self.db)
        user = self.db.get_or_create_user("u1")
        user.withdrawable_balance = 100

    def test_successful_withdrawal(self):
        req = self.withdrawal_service.request_withdrawal("u1", 50)
        self.assertEqual(req.status, "processing")
        self.assertEqual(self.db.get_or_create_user("u1").withdrawable_balance, 50)

    def test_cannot_withdraw_twice_within_24h(self):
        self.withdrawal_service.request_withdrawal("u1", 10)
        with self.assertRaises(PermissionError):
            self.withdrawal_service.request_withdrawal("u1", 10)

    def test_can_withdraw_after_24h(self):
        self.withdrawal_service.request_withdrawal("u1", 10)
        user = self.db.get_or_create_user("u1")
        # simulate 24+ hours passing
        user.last_withdrawal_at = datetime.utcnow() - timedelta(hours=25)
        req = self.withdrawal_service.request_withdrawal("u1", 10)
        self.assertEqual(req.status, "processing")

    def test_cannot_withdraw_more_than_balance(self):
        with self.assertRaises(ValueError):
            self.withdrawal_service.request_withdrawal("u1", 1000)


class TestFailedPayoutRecovery(unittest.TestCase):
    def setUp(self):
        self.db = InMemoryDB()
        self.withdrawal_service = WithdrawalService(self.db)
        self.recovery_service = PayoutRecoveryService(self.db)
        user = self.db.get_or_create_user("u1")
        user.withdrawable_balance = 100

    def test_failed_withdrawal_credits_balance_back(self):
        req = self.withdrawal_service.request_withdrawal("u1", 40)
        self.assertEqual(self.db.get_or_create_user("u1").withdrawable_balance, 60)

        self.recovery_service.mark_withdrawal_outcome(req.request_id, "failed")
        self.assertEqual(self.db.get_or_create_user("u1").withdrawable_balance, 100)

    def test_user_can_retry_immediately_after_failure(self):
        req = self.withdrawal_service.request_withdrawal("u1", 40)
        self.recovery_service.mark_withdrawal_outcome(req.request_id, "cancelled")
        # Should NOT raise PermissionError even though <24h has passed.
        retry = self.withdrawal_service.request_withdrawal("u1", 40)
        self.assertEqual(retry.status, "processing")

    def test_successful_withdrawal_is_not_reversible(self):
        req = self.withdrawal_service.request_withdrawal("u1", 40)
        self.recovery_service.mark_withdrawal_outcome(req.request_id, "success")
        self.assertEqual(self.db.get_or_create_user("u1").withdrawable_balance, 60)

    def test_cannot_finalize_same_request_twice(self):
        req = self.withdrawal_service.request_withdrawal("u1", 40)
        self.recovery_service.mark_withdrawal_outcome(req.request_id, "failed")
        with self.assertRaises(ValueError):
            self.recovery_service.mark_withdrawal_outcome(req.request_id, "failed")


if __name__ == "__main__":
    unittest.main()
