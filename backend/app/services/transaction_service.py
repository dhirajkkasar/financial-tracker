"""
TransactionService — thin wrapper over TransactionRepository.
"""
from __future__ import annotations

import hashlib
import math
import uuid

from app.middleware.error_handler import DuplicateError, NotFoundError, ValidationError
from app.models.transaction import Transaction
from app.repositories.unit_of_work import UnitOfWork, IUnitOfWorkFactory
from app.schemas.transaction import TransactionCreate, TransactionUpdate

LOT_TYPES = {"BUY", "SIP", "CONTRIBUTION", "VEST"}
ALLOWED_PAGE_SIZES = {10, 25, 50}


_MONEY_IN = {"BUY", "SIP", "CONTRIBUTION", "VEST", "SWITCH_IN"}
_MONEY_OUT = {"SELL", "REDEMPTION", "DIVIDEND", "WITHDRAWAL", "SWITCH_OUT", "TRANSFER"}


def _signed_paise(txn_type: str, amount_inr: float) -> int:
    """Paise with the sign the type implies (purchases negative, proceeds positive).

    A purchase typed as a positive amount would count as money received and inflate XIRR.
    INTEREST, BILLING and BONUS keep the caller's sign: corrections and TDS go either way.
    """
    paise = round(amount_inr * 100)
    if txn_type in _MONEY_IN:
        return -abs(paise)
    if txn_type in _MONEY_OUT:
        return abs(paise)
    return paise


def _generate_txn_id(asset_id: int, txn_type: str, date: str, amount_paise: int, units) -> str:
    raw = f"{asset_id}|{txn_type}|{date}|{amount_paise}|{units or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()


class TransactionService:
    def __init__(self, uow_factory: IUnitOfWorkFactory):
        self._uow_factory = uow_factory

    def create(self, asset_id: int, body: TransactionCreate) -> Transaction:
        with self._uow_factory() as uow:
            asset = uow.assets.get_by_id(asset_id)
            if not asset:
                raise NotFoundError(f"Asset {asset_id} not found")

            amount_paise = _signed_paise(body.type.value, body.amount_inr)
            charges_paise = round(body.charges_inr * 100)

            txn_id = body.txn_id or _generate_txn_id(
                asset_id, body.type.value, str(body.date), amount_paise, body.units
            )

            if uow.transactions.get_by_txn_id(txn_id):
                raise DuplicateError(f"Transaction with txn_id {txn_id} already exists")

            lot_id = body.lot_id
            if lot_id is None and body.type.value in LOT_TYPES:
                lot_id = str(uuid.uuid4())

            return uow.transactions.create(
                txn_id=txn_id,
                asset_id=asset_id,
                type=body.type,
                date=body.date,
                units=body.units,
                price_per_unit=body.price_per_unit,
                forex_rate=body.forex_rate,
                amount_inr=amount_paise,
                charges_inr=charges_paise,
                lot_id=lot_id,
                notes=body.notes,
            )

    def list_paginated(self, asset_id: int, page: int, page_size: int):
        if page_size not in ALLOWED_PAGE_SIZES:
            raise ValidationError(f"page_size must be one of {sorted(ALLOWED_PAGE_SIZES)}, got {page_size}")
        with self._uow_factory() as uow:
            total = uow.transactions.count_by_asset(asset_id)
            txns = uow.transactions.list_by_asset_paginated(asset_id, page, page_size)
            return txns, total

    def update(self, asset_id: int, txn_id_int: int, body: TransactionUpdate) -> Transaction:
        with self._uow_factory() as uow:
            txn = uow.transactions.get_by_id(txn_id_int)
            if not txn or txn.asset_id != asset_id:
                raise NotFoundError(f"Transaction {txn_id_int} not found for asset {asset_id}")
            update_data = body.model_dump(exclude_none=True)
            if "amount_inr" in update_data:
                txn_type = (body.type or txn.type).value
                update_data["amount_inr"] = _signed_paise(txn_type, update_data["amount_inr"])
            if "charges_inr" in update_data:
                update_data["charges_inr"] = round(update_data["charges_inr"] * 100)
            return uow.transactions.update(txn, **update_data)

    def delete(self, asset_id: int, txn_id_int: int) -> None:
        with self._uow_factory() as uow:
            txn = uow.transactions.get_by_id(txn_id_int)
            if not txn or txn.asset_id != asset_id:
                raise NotFoundError(f"Transaction {txn_id_int} not found for asset {asset_id}")
            uow.transactions.delete(txn)
