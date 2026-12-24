"""The monthly email, sent after the scheduled statement check to the default member's own address.

It holds amounts, by the user's choice, but never a PAN, an account or folio number, or a file name: those can
sit in asset names, file names and reasons, so FDs are named by bank and member, files by kind and member, and
reasons are masked.
"""
from __future__ import annotations

import logging
import re
import smtplib
import ssl
from dataclasses import dataclass
from datetime import date, timedelta
from email.message import EmailMessage
from typing import Callable, Optional, Protocol

from app.models.asset import AssetType
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.schemas.inbox import CheckResponse
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD, MailboxError
from app.services.inbox.secret_store import ISecretStore
from app.services.inbox.summary_view import GoalBar, Report, TypeRow, as_html, as_text

logger = logging.getLogger(__name__)

MATURING_WITHIN = timedelta(days=45)
_MONTH_AGO = timedelta(days=30)

_TYPE_LABELS = {
    "MF": "Mutual Funds", "STOCK_IN": "Indian Stocks", "STOCK_US": "US Stocks", "RSU": "RSUs", "FD": "Fixed Deposits",
    "RD": "Recurring Deposits", "PPF": "PPF", "EPF": "EPF", "NPS": "NPS", "GOLD": "Gold", "SGB": "Gold",
    "REAL_ESTATE": "Real Estate",
}
_KIND_LABELS = {
    "cas": "CAMS statement", "cdsl": "CDSL eCAS", "mfcentral": "MF Central CAS", "mfu": "MFU statement", "nps": "NPS statement",
    "epf": "EPF passbook", "ppf": "PPF statement", "zerodha": "Zerodha trades", "contract_note": "contract note", "ibkr": "IBKR trades",
    "fidelity_open": "Fidelity open lots", "fidelity_closed": "Fidelity closed lots", "hdfc_fd": "HDFC FD advice",
    "icici_fd": "ICICI FD advice", "sbi_fd": "SBI FD advice", "paasa": "Paasa weekly snapshot", "paasa_order": "Paasa order",
}
_PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_NUMBER = re.compile(r"\b[\dX]*\d[\dX]{4,}\b")       # account, folio and masked numbers: 5 or more characters


class ISender(Protocol):
    def send(self, to: str, subject: str, body: str, html: str) -> None: ...


def _smtp():
    return smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60, context=ssl.create_default_context())


class GmailSender:
    """Sends from the statements mailbox, with its app password. Only to an address the household registered."""

    def __init__(self, secrets: ISecretStore, connect: Callable = _smtp):
        self._secrets = secrets
        self._connect = connect

    def send(self, to: str, subject: str, body: str, html: str) -> None:
        address, password = self._secrets.get(ADDRESS), self._secrets.get(APP_PASSWORD)
        if not address or not password:
            raise MailboxError("The mailbox is not set up yet. Run: fintrack inbox setup")
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = address, to, subject
        msg.set_content(body)
        msg.add_alternative(html, subtype="html")
        with self._connect() as smtp:
            smtp.login(address, password)
            smtp.send_message(msg)


def inr(amount: float) -> str:
    """Indian grouping, whole rupees: ₹12,34,567."""
    whole = round(abs(amount))
    digits = str(whole)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = [head[max(0, i - 2):i] for i in range(len(head), 0, -2)][::-1]
        digits = ",".join(groups + [tail])
    return ("−" if amount < 0 and whole else "") + "₹" + digits


def inr_short(amount: float) -> str:
    """₹12.3 L, ₹1.23 Cr: as `formatINRShort` in the web app."""
    size, sign = abs(amount), "−" if round(amount) < 0 else ""
    if size >= 9_999_500:
        return f"{sign}₹{size / 1_00_00_000:.2f} Cr"
    return f"{sign}₹{size / 1_00_000:.1f} L" if size >= 99_999.5 else inr(amount)


def _day(d: date) -> str:
    return f"{d.day:02d} {d:%b %Y}"


def _safe(text: str) -> str:
    return _NUMBER.sub("…", _PAN.sub("the PAN", text))


def _kind(kind: Optional[str]) -> str:
    return _KIND_LABELS.get(kind or "", "An unrecognised file")


@dataclass
class MonthlySummary:
    uow_factory: IUnitOfWorkFactory
    overview: Callable[[], dict]
    breakdown: Callable[[], dict]
    missing: Callable[[], list[dict]]
    goals: Callable[[], list]           # GoalResponse of every goal
    sender: ISender
    today: Callable[[], date] = date.today

    def send(self, check: CheckResponse) -> None:
        with self.uow_factory() as uow:
            default = uow.members.get_default()
            to = (uow.member_addresses.by_member().get(default.id) or [None])[0] if default else None
        if not to:
            logger.info("Monthly summary not sent: the default member has no email address")
            return
        self.sender.send(to, *self.compose(check))

    def compose(self, check: CheckResponse) -> tuple[str, str, str]:
        """Subject, plain text and HTML. No amount in the subject: it shows on a locked phone."""
        report = self._report(check)
        return f"Portfolio for {report.month}", as_text(report), as_html(report)

    def _report(self, check: CheckResponse) -> Report:
        today = self.today()
        with self.uow_factory() as uow:
            names = {m.id: m.name for m in uow.members.list_all()}
            earlier = [s for s in uow.snapshots.list_aggregated(to_date=today - _MONTH_AGO)]
            maturing = [(a.member_id, a.fd_detail) for a in uow.assets.list(asset_type=AssetType.FD, active=True)
                        if a.fd_detail is not None and today <= a.fd_detail.maturity_date <= today + MATURING_WITHIN]
        whose = lambda member_id: names.get(member_id, "someone not known")  # noqa: E731
        total = self.overview().get("total_current_value") or 0.0

        types = [TypeRow(_TYPE_LABELS.get(row["asset_type"], row["asset_type"]), inr(row.get("total_invested") or 0),
                         inr(row.get("total_current_value") or 0),
                         f"{row['xirr'] * 100:.2f}%" if row.get("xirr") is not None else "—")
                 for row in sorted(self.breakdown().get("breakdown", []), key=lambda r: -(r.get("total_current_value") or 0))]

        lines = []
        files = [f for f in check.files if f.status in ("saved", "matched", "waiting")]
        if not files:
            lines.append("Nothing new arrived.")
        groups: dict[tuple, list] = {}
        for f in files:
            if f.status != "waiting":
                groups.setdefault((f.kind, f.member_id, f.status), []).append(f)
        for (kind, member_id, status), same in groups.items():
            count = f"{len(same)} files, " if len(same) > 1 else ""
            if status == "matched":
                said = "already in the tracker"
            else:
                added = sum(f.added for f in same)
                said = f"{added} added" if added else "corrected"
                if added and any(f.added == 0 for f in same):
                    said += ", the rest corrected"
            lines.append(f"{_kind(kind)} for {whose(member_id)}: {count}{said}")
        for f in files:
            if f.status == "waiting":
                lines.append(f"{_kind(f.kind)} for {whose(f.member_id)} is waiting for you: {_safe('; '.join(f.reasons))}")
        sections = [("This month's statements", lines)]
        notes = [r for f in files if f.status != "waiting" for r in f.reasons]
        if notes:
            sections.append(("Differences to look at", [_safe(r) for r in notes]))
        gone = self.missing()
        if gone:
            sections.append(("Statements not received", [
                f"{_kind(m['kind'])} for {whose(m['member_id'])} has not come since {_day(m['last_received'].date())}" for m in gone]))
        if maturing:
            lines = []
            for member_id, fd in sorted(maturing, key=lambda m: m[1].maturity_date):
                amount = f": {inr(fd.maturity_amount / 100)}" if fd.maturity_amount else ""
                lines.append(f"{fd.bank} FD of {whose(member_id)}, {inr(fd.principal_amount / 100)}, "
                             f"matures on {_day(fd.maturity_date)}{amount}")
            sections.append((f"FDs maturing in the next {MATURING_WITHIN.days} days", lines))
        change, fell = self._change(total, earlier[-1] if earlier else None)
        return Report(month=f"{today:%B %Y}", net_worth=inr(total), change=change, fell=fell, goals=self._goal_bar(),
                      types=types, sections=sections)

    def _goal_bar(self) -> Optional[GoalBar]:
        """What all goals hold together against their targets together, as `GoalsProgress` on the Overview page."""
        goals = self.goals()
        target, current = sum(g.target_amount_inr for g in goals), sum(g.current_value_inr for g in goals)
        if target <= 0:
            return None
        return GoalBar(pct=min(100.0, max(0.0, current / target * 100)), held=f"{inr_short(current)} of {inr_short(target)}",
                       left="Targets reached" if current >= target else f"{inr_short(target - current)} to go")

    @staticmethod
    def _change(total: float, earlier: Optional[dict]) -> tuple[Optional[str], bool]:
        """The change since the earlier snapshot in words, and whether it is a fall."""
        if not earlier or not earlier["total_value_paise"]:
            return None, False
        before = earlier["total_value_paise"] / 100
        change = total - before
        when = earlier["date"] if isinstance(earlier["date"], date) else date.fromisoformat(str(earlier["date"]))
        word = "up" if change >= 0 else "down"
        return f"{word} {inr(abs(change))} ({abs(change) / before * 100:.1f}%) since {_day(when)}", change < 0


def check_and_report(check: Callable[[], CheckResponse], summary: MonthlySummary, notifier) -> Callable[[], CheckResponse]:
    """The scheduled statement check: check, then the monthly email. An email that cannot go does not undo the check."""
    def run() -> CheckResponse:
        result = check()
        try:
            summary.send(result)
        except Exception as exc:
            logger.warning("Monthly summary not sent: %s", exc)
            notifier.notify("Portfolio tracker", f"The monthly email could not be sent: {exc}")
        return result
    return run
