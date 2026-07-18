"""
storage.py
----------
In-memory "repositories" that stand in for database tables.

Why in-memory and not a real database?
For an assignment like this, an in-memory store keeps the code runnable with
zero setup (no DB server needed to review it) while still keeping the data
access logic cleanly separated from business logic (services.py). Swapping
this for a real database later only means rewriting this file -- the
services and API layers would not need to change. The exact SQL schema this
maps to is documented in README.md.
"""

from models import User, Sale, Transaction, WithdrawalRequest


class InMemoryDB:
    def __init__(self):
        self.users: dict[str, User] = {}
        self.sales: dict[str, Sale] = {}
        self.transactions: dict[str, Transaction] = {}
        self.withdrawal_requests: dict[str, WithdrawalRequest] = {}

    # ---- Users -----------------------------------------------------
    def get_or_create_user(self, user_id: str) -> User:
        if user_id not in self.users:
            self.users[user_id] = User(user_id=user_id, name=user_id)
        return self.users[user_id]

    # ---- Sales -------------------------------------------------------
    def add_sale(self, sale: Sale) -> Sale:
        self.sales[sale.sale_id] = sale
        return sale

    def get_sale(self, sale_id: str) -> Sale | None:
        return self.sales.get(sale_id)

    def pending_sales_without_advance(self, user_id: str | None = None):
        for sale in self.sales.values():
            if sale.status == "pending" and not sale.advance_given:
                if user_id is None or sale.user_id == user_id:
                    yield sale

    def sales_for_user(self, user_id: str):
        return [s for s in self.sales.values() if s.user_id == user_id]

    # ---- Transactions --------------------------------------------------
    def add_transaction(self, txn: Transaction) -> Transaction:
        self.transactions[txn.transaction_id] = txn
        return txn

    def get_transaction(self, transaction_id: str) -> Transaction | None:
        return self.transactions.get(transaction_id)

    def transactions_for_user(self, user_id: str):
        return [t for t in self.transactions.values() if t.user_id == user_id]

    # ---- Withdrawal requests --------------------------------------------
    def add_withdrawal_request(self, req: WithdrawalRequest) -> WithdrawalRequest:
        self.withdrawal_requests[req.request_id] = req
        return req

    def get_withdrawal_request(self, request_id: str) -> WithdrawalRequest | None:
        return self.withdrawal_requests.get(request_id)

    def withdrawals_for_user(self, user_id: str):
        return [w for w in self.withdrawal_requests.values() if w.user_id == user_id]
