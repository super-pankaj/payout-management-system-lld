# User Payout Management System — LLD

A low-level design and working implementation for both assignment questions:

- **Question 1** — User Payout Management System (advance payouts, reconciliation, final payout, withdrawal restrictions)
- **Question 2** — Failed Payout Recovery

Written in Python with an in-memory data store (swap-able for a real database — schema below) and a small Flask REST API on top.

> **Note on the worked example in the PDF:** The PDF's "Final Payout = ₹68" is the *sum of the incremental settlement adjustments* made during reconciliation (−4 + 36 + 36), **not** the user's total lifetime balance. The user's actual total withdrawable balance is the advance already paid (₹12) **plus** that settlement (₹68) = **₹80** — which correctly equals the two approved ₹40 sales paying out in full while the rejected sale nets ₹0. `demo.py` walks through this with assertions so you can see the math for yourself, and this is explained again in [Design Decisions](#key-design-decisions--trade-offs).

---

## 1. Project Structure

```
payout_system/
├── models.py            # Entities: User, Sale, Transaction, WithdrawalRequest
├── storage.py            # In-memory repositories (stand-in for a database)
├── services.py            # All business logic (the "LLD" core)
├── api.py                  # Flask REST API (also serves the frontend at "/")
├── frontend/
│   └── index.html          # Single-file JS test console (no build step, no dependencies)
├── demo.py                  # Runs the PDF's exact example end-to-end
├── tests.py                  # unittest suite covering rules + edge cases
└── requirements.txt
```

## 1a. The Frontend (Test Console)

`frontend/index.html` is a plain HTML/CSS/JavaScript page (no React, no
build tools — just `fetch()` calls) that lets you exercise every
functionality from the browser instead of using `curl`:

- Create pending sales for a user
- Run the advance-payout batch job and watch the ledger update
- Approve / reject sales and see the final settlement adjustment
- Request a withdrawal and see the 24-hour cooldown enforced
- **Simulate a payment gateway reporting a withdrawal as `success`, `failed`,
  or `cancelled`** — this is the live demo for Question 2 (Failed Payout
  Recovery): mark a withdrawal `failed` and watch the balance get credited
  back automatically.
- A live transaction ledger table showing every credit/debit

It's served automatically by the Flask backend — just run `python api.py`
and open `http://127.0.0.1:5000` in your browser. (It can also be opened
as a standalone file; in that case, type the backend URL into the "backend
URL" field at the top right.)

## 2. How to Run

```bash
# 1. Install dependencies
pip install -r requirements.txt

# 2. Run the worked example from the PDF (pure backend, no server needed)
python demo.py

# 3. Run the test suite
python -m unittest tests.py -v

# 4. Start the server (API + frontend test console together)
python api.py
# -> Open http://127.0.0.1:5000 in your browser to use the test console
# -> Or hit the JSON API directly at the same address, see endpoint list below
```

---

## 3. Entities & Database Schema

Even though the reference implementation uses in-memory Python objects (for
zero-setup reviewability), it was designed to map directly onto these SQL
tables:

```sql
CREATE TABLE users (
    user_id               VARCHAR PRIMARY KEY,
    name                  VARCHAR,
    withdrawable_balance  DECIMAL(12,2) NOT NULL DEFAULT 0,
    last_withdrawal_at    TIMESTAMP NULL
);

CREATE TABLE sales (
    sale_id        VARCHAR PRIMARY KEY,
    user_id        VARCHAR NOT NULL REFERENCES users(user_id),
    brand          VARCHAR NOT NULL,
    earning        DECIMAL(12,2) NOT NULL,
    status         VARCHAR NOT NULL DEFAULT 'pending'
                       CHECK (status IN ('pending','approved','rejected')),
    advance_paid   DECIMAL(12,2) NOT NULL DEFAULT 0,
    advance_given  BOOLEAN NOT NULL DEFAULT FALSE,
    reconciled     BOOLEAN NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMP NOT NULL DEFAULT now(),
    reconciled_at  TIMESTAMP NULL,
    INDEX idx_sales_pending_no_advance (status, advance_given),
    INDEX idx_sales_user (user_id)
);

CREATE TABLE transactions (           -- append-only ledger, the audit trail
    transaction_id    VARCHAR PRIMARY KEY,
    user_id            VARCHAR NOT NULL REFERENCES users(user_id),
    amount              DECIMAL(12,2) NOT NULL,   -- can be negative (clawback)
    type                 VARCHAR NOT NULL
                         CHECK (type IN ('advance','final_settlement','withdrawal')),
    status               VARCHAR NOT NULL,
    created_at           TIMESTAMP NOT NULL DEFAULT now(),
    INDEX idx_txn_user (user_id)
);

CREATE TABLE transaction_sales (       -- many-to-many: one advance txn can
    transaction_id VARCHAR REFERENCES transactions(transaction_id),  -- cover many sales
    sale_id         VARCHAR REFERENCES sales(sale_id),
    PRIMARY KEY (transaction_id, sale_id)
);

CREATE TABLE withdrawal_requests (
    request_id      VARCHAR PRIMARY KEY,
    user_id          VARCHAR NOT NULL REFERENCES users(user_id),
    amount            DECIMAL(12,2) NOT NULL,
    status            VARCHAR NOT NULL
                        CHECK (status IN ('processing','success','failed','cancelled','rejected')),
    transaction_id    VARCHAR REFERENCES transactions(transaction_id),
    created_at         TIMESTAMP NOT NULL DEFAULT now()
);
```

**ER relationships**

```
users (1) ──── (many) sales
users (1) ──── (many) transactions
users (1) ──── (many) withdrawal_requests
transactions (1) ──── (many) transaction_sales ──── (many) sales
withdrawal_requests (1) ──── (1) transactions
```

Why a separate `transactions` ledger instead of just a `balance` column?
A balance column can silently drift if a bug ever double-updates it. A
ledger of every credit/debit is append-only and auditable — the balance is
always *derivable* by summing transactions, and `SELECT SUM(amount) FROM
transactions WHERE user_id = ?` should always equal `users.withdrawable_balance`.
For a fresher's assignment we still maintain the balance as a running column
(for O(1) reads) but the ledger acts as the source of truth for audits/reconciliation jobs.

---

## 4. Class Design

```
User                     Sale                        Transaction
├─ user_id               ├─ sale_id                  ├─ transaction_id
├─ name                  ├─ user_id                  ├─ user_id
├─ withdrawable_balance  ├─ brand                     ├─ amount
└─ last_withdrawal_at    ├─ earning                   ├─ type (advance/final_settlement/withdrawal)
                         ├─ status                    ├─ status
                         ├─ advance_paid               ├─ related_sale_ids
                         ├─ advance_given (guard)      └─ created_at
                         ├─ reconciled (guard)
                         └─ reconciled_at
WithdrawalRequest
├─ request_id
├─ user_id
├─ amount
├─ status
└─ transaction_id

Services (business logic, stateless — operate on the DB layer)
├─ AdvancePayoutService.run_advance_payout_job(user_id=None)
├─ ReconciliationService.reconcile_sale(sale_id, new_status)
├─ WithdrawalService.request_withdrawal(user_id, amount)
└─ PayoutRecoveryService.mark_withdrawal_outcome(request_id, outcome)
```

`storage.InMemoryDB` plays the role of the repository/DAO layer — the
services never touch raw dictionaries directly, so swapping it for a real
`SQLAlchemy`/`Mongo` implementation later only means rewriting `storage.py`.

---

## 5. API Endpoints

| Method | Endpoint                                | Body                              | Purpose |
|--------|------------------------------------------|------------------------------------|---------|
| POST   | `/sales`                                  | `{userId, brand, earning}`         | Create a new pending sale |
| GET    | `/users/<userId>/sales`                   | —                                   | List a user's sales |
| POST   | `/sales/<saleId>/reconcile`               | `{status: approved\|rejected}`     | Reconcile a sale, computes final payout |
| POST   | `/payouts/advance/run`                    | `{userId?}` (optional)             | Trigger the advance-payout batch job |
| POST   | `/withdrawals`                             | `{userId, amount}`                  | Request a withdrawal (enforces 24h rule) |
| POST   | `/withdrawals/<requestId>/outcome`         | `{outcome: success\|failed\|cancelled\|rejected}` | Report a payout outcome (Q2 recovery) |
| GET    | `/users/<userId>/balance`                  | —                                   | Current withdrawable balance |
| GET    | `/users/<userId>/withdrawals`               | —                                   | List a user's withdrawal requests |
| GET    | `/users/<userId>/transactions`              | —                                   | Full ledger for a user |

Example flow with `curl`:

```bash
curl -X POST localhost:5000/sales -H "Content-Type: application/json" \
     -d '{"userId":"john_doe","brand":"brand_1","earning":40}'

curl -X POST localhost:5000/payouts/advance/run

curl -X POST localhost:5000/sales/<saleId>/reconcile -H "Content-Type: application/json" \
     -d '{"status":"approved"}'

curl -X POST localhost:5000/withdrawals -H "Content-Type: application/json" \
     -d '{"userId":"john_doe","amount":50}'

curl -X POST localhost:5000/withdrawals/<requestId>/outcome -H "Content-Type: application/json" \
     -d '{"outcome":"failed"}'
```

---

## 6. Key Design Decisions & Trade-offs

1. **Idempotent advance payouts via a guard flag (`advance_given`).**
   Rather than trying to detect duplicates after the fact, each `Sale` row
   carries a boolean that is flipped the moment it is advanced. The batch
   job's query (`pending AND NOT advance_given`) makes it *structurally
   impossible* to advance the same sale twice, even if the cron job
   double-fires or is retried after a crash. This is simpler and safer
   than de-duplicating a log of "advance events" after the fact.

2. **A sale can only be reconciled once (`reconciled` guard).** Same
   reasoning — this prevents a duplicate admin action (or a retried
   request) from double-applying the settlement adjustment.

3. **"Final Payout" is an incremental adjustment, not a total.** As shown
   in the PDF's own worked example, the ₹68 figure is `earning -
   advance_paid` summed across sales for *that reconciliation batch* — it
   is added on top of whatever advance was already paid out, not instead
   of it. I kept this as an explicit `final_settlement` transaction type
   in the ledger, separate from `advance`, so the two are never confused
   and the full history (what was paid when, and why) is always visible.

4. **The 24-hour withdrawal cooldown is tracked as a single timestamp on
   the user (`last_withdrawal_at`)**, not a counter. This is O(1) to check
   and matches the rule as stated ("one withdrawal every 24 hours" — not
   "N per day"). A sliding-window rate limiter (e.g. Redis with a TTL key)
   would be the natural production upgrade if this needs to scale across
   multiple app servers.

5. **Failed/cancelled/rejected withdrawals reset the cooldown timer.**
   The requirement says a failed payout should let the user "initiate
   another withdrawal for that amount" — if we left the 24h timer running,
   a failed transfer would effectively punish the user for the payment
   gateway's failure. So `PayoutRecoveryService` both credits the balance
   back *and* clears `last_withdrawal_at`, letting them retry immediately.
   This is a judgment call — an alternative, stricter design could keep
   the cooldown running to prevent retry abuse; I chose the user-friendly
   interpretation and documented it here so it's an explicit, discussable
   decision rather than a hidden side effect.

6. **Money is deducted from the balance the moment a withdrawal is
   *initiated*, not when it succeeds.** This avoids a race condition where
   a user could fire off multiple withdrawal requests before the first one
   settles and drain more than their balance. If the withdrawal later
   fails, the amount is credited back (see decision 5).

7. **In-memory storage instead of a real database.** Chosen purely so the
   grader can run `python demo.py` with zero setup. The repository pattern
   (`storage.py`) isolates this decision — the SQL schema above is what
   this would become in production, and only `storage.py` would need to
   change.

---

## 7. Edge Cases Handled

- Advance-payout job run multiple times → no double-advance (guarded by `advance_given`).
- Reconciling the same sale twice → raises an error (guarded by `reconciled`).
- Reconciling a sale to an invalid status → rejected with a clear error.
- Withdrawing more than the current balance → rejected.
- Withdrawing twice within 24 hours → rejected with the remaining wait time.
- A withdrawal later reported `failed` / `cancelled` / `rejected` → balance is
  credited back and the user can retry immediately (Question 2).
- A withdrawal already marked `success` cannot later be "reversed" — you can
  only finalize a `processing` request once.
- Sales with zero eligible advance (e.g. already approved/rejected before
  ever being advanced) are simply skipped by the batch job, not errored.

## 8. What I'd Add With More Time

- Move from in-memory storage to Postgres via SQLAlchemy, with the schema in Section 3.
- Real payment-gateway webhook integration for `POST /withdrawals/<id>/outcome` instead of a manual call.
- Idempotency keys on the API endpoints themselves (in addition to the DB-level guards) to protect against duplicate HTTP retries.
- Pagination on the `/transactions` and `/sales` list endpoints.
- Authentication/authorization (admin-only reconciliation endpoint, user-scoped everything else).
