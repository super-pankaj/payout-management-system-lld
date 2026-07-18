"""
api.py
------
A Flask REST API wrapping the services, and also serves the test frontend
in frontend/index.html at the root URL.

Run with:   python api.py
Then open:  http://127.0.0.1:5000   <- interactive test console (frontend)

See README.md for the full endpoint list with example curl commands.
"""

from flask import Flask, request, jsonify, send_from_directory

from models import Sale, new_id
from storage import InMemoryDB
from services import (
    AdvancePayoutService,
    ReconciliationService,
    WithdrawalService,
    PayoutRecoveryService,
)

app = Flask(__name__, static_folder="frontend", static_url_path="")

# Allow the frontend to call this API even if it's opened from a different
# origin (e.g. a plain file:// page, or a separate dev server on another
# port). If you serve the frontend FROM this Flask app (recommended, see
# the "/" route below) you don't strictly need this, but it's harmless.
try:
    from flask_cors import CORS
    CORS(app)
except ImportError:
    pass

# A single shared in-memory "database" for this process.
db = InMemoryDB()
advance_service = AdvancePayoutService(db)
reconciliation_service = ReconciliationService(db)
withdrawal_service = WithdrawalService(db)
recovery_service = PayoutRecoveryService(db)


def error_response(message: str, status: int = 400):
    return jsonify({"error": message}), status


# ---------------------------------------------------------------------
# Frontend (serves frontend/index.html at the root URL)
# ---------------------------------------------------------------------

@app.get("/")
def serve_frontend():
    return send_from_directory(app.static_folder, "index.html")


# ---------------------------------------------------------------------
# Sales
# ---------------------------------------------------------------------

@app.post("/sales")
def create_sale():
    """Create a new pending sale. Body: {userId, brand, earning}"""
    data = request.get_json(force=True)
    try:
        sale = Sale(
            sale_id=new_id("sale"),
            user_id=data["userId"],
            brand=data["brand"],
            earning=float(data["earning"]),
        )
    except (KeyError, TypeError, ValueError):
        return error_response("userId, brand and earning are required")
    db.add_sale(sale)
    return jsonify(sale.__dict__), 201


@app.get("/users/<user_id>/sales")
def list_sales(user_id):
    sales = db.sales_for_user(user_id)
    return jsonify([s.__dict__ for s in sales])


@app.post("/sales/<sale_id>/reconcile")
def reconcile_sale(sale_id):
    """Body: {status: 'approved' | 'rejected'}"""
    data = request.get_json(force=True)
    status = data.get("status")
    try:
        txn = reconciliation_service.reconcile_sale(sale_id, status)
    except ValueError as e:
        return error_response(str(e))
    return jsonify(txn.__dict__)


# ---------------------------------------------------------------------
# Advance payout batch job
# ---------------------------------------------------------------------

@app.post("/payouts/advance/run")
def run_advance_payout():
    """Optional body: {userId} to scope the run to one user."""
    data = request.get_json(silent=True) or {}
    user_id = data.get("userId")
    txns = advance_service.run_advance_payout_job(user_id)
    return jsonify([t.__dict__ for t in txns])


# ---------------------------------------------------------------------
# Withdrawals
# ---------------------------------------------------------------------

@app.post("/withdrawals")
def request_withdrawal():
    """Body: {userId, amount}"""
    data = request.get_json(force=True)
    try:
        req = withdrawal_service.request_withdrawal(data["userId"], float(data["amount"]))
    except (ValueError, KeyError, TypeError) as e:
        return error_response(str(e))
    except PermissionError as e:
        return error_response(str(e), status=429)
    return jsonify(req.__dict__), 201


@app.post("/withdrawals/<request_id>/outcome")
def withdrawal_outcome(request_id):
    """Body: {outcome: 'success' | 'failed' | 'cancelled' | 'rejected'}"""
    data = request.get_json(force=True)
    try:
        req = recovery_service.mark_withdrawal_outcome(request_id, data.get("outcome"))
    except ValueError as e:
        return error_response(str(e))
    return jsonify(req.__dict__)


@app.get("/users/<user_id>/withdrawals")
def list_withdrawals(user_id):
    reqs = db.withdrawals_for_user(user_id)
    return jsonify([w.__dict__ for w in reqs])


# ---------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------

@app.get("/users/<user_id>/balance")
def get_balance(user_id):
    user = db.get_or_create_user(user_id)
    return jsonify({
        "userId": user.user_id,
        "withdrawableBalance": user.withdrawable_balance,
        "lastWithdrawalAt": user.last_withdrawal_at.isoformat() if user.last_withdrawal_at else None,
    })


@app.get("/users/<user_id>/transactions")
def get_transactions(user_id):
    txns = db.transactions_for_user(user_id)
    return jsonify([t.__dict__ for t in txns])


if __name__ == "__main__":
    app.run(debug=True)
