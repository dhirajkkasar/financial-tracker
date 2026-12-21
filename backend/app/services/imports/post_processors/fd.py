from datetime import date
from typing import ClassVar

from app.services.imports.fd_reconciler import differences


class FDPostProcessor:
    """Stores the terms from an FD advice, or corrects the stored ones to match the bank."""
    asset_types: ClassVar[list[str]] = ["FD"]

    def process(self, asset, import_result, uow) -> None:
        deposit = import_result.deposit
        if deposit is None:
            return
        matured = deposit.maturity_date <= date.today()
        terms = dict(interest_rate_pct=deposit.rate_pct, maturity_date=deposit.maturity_date,
                     maturity_amount=round(deposit.maturity_inr * 100))
        fd = uow.fd.get_by_asset_id(asset.id)
        if fd is None:
            uow.fd.create(asset_id=asset.id, bank=deposit.bank, fd_type="FD", principal_amount=round(deposit.principal_inr * 100),
                          compounding=deposit.compounding, start_date=deposit.start_date, is_matured=matured, **terms)
            asset.is_active = not matured
            return
        if not asset.identifier:
            asset.identifier = deposit.identifier       # tells it apart from an equal deposit made the same day
        if differences(fd, deposit):
            # Closed only because the wrong date passed. One closed before its date was closed by the user.
            if fd.is_matured and fd.maturity_date <= date.today():
                fd.is_matured = matured
                asset.is_active = not matured
            uow.fd.update(fd, **terms)
