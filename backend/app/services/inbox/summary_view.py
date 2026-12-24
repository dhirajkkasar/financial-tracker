"""How the monthly email looks: the same report as plain text and as HTML. No figures are worked out here.

Mail programs drop style sheets, flexbox and web fonts, so the HTML is tables with inline styles. The colours are
the web app's light theme (`frontend/app/globals.css`).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from typing import Optional

_PAGE, _CARD, _LINE, _SOFT, _INK, _GREY = "#f5f5f2", "#ffffff", "#e2e2dc", "#ecece6", "#1a1a18", "#5f5f5a"
_GAIN, _LOSS, _GOLD = "#047857", "#c42121", "#a57c33"
_SANS = "font-family:'DM Sans',-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_SERIF = "font-family:'DM Serif Display',Georgia,'Times New Roman',serif;font-weight:400"
_TABLE = 'role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0"'


@dataclass
class GoalBar:
    """All goals as one, as on the Overview page."""
    pct: float          # 0 to 100
    held: str           # "₹10.0 L of ₹40.0 L"
    left: str           # "₹30.0 L to go"


@dataclass
class TypeRow:
    label: str
    invested: str
    value: str
    xirr: str


@dataclass
class Report:
    month: str
    net_worth: str
    change: Optional[str]           # "up ₹50,000 (5.0%) since 21 Nov 2026"
    fell: bool
    goals: Optional[GoalBar]
    types: list[TypeRow]
    sections: list[tuple[str, list[str]]] = field(default_factory=list)     # title and lines
    footer: str = "Details are on the Imports page of the tracker."


def as_text(r: Report) -> str:
    lines = [f"Net worth {r.net_worth}{f', {r.change}' if r.change else ''}."]
    if r.goals:
        lines += ["", f"All goals together: {r.goals.pct:.1f}%", f"  {r.goals.held}, {r.goals.left}"]
    lines += ["", "By type (invested · current value · XIRR)"]
    lines += [f"  {t.label}: {t.invested} · {t.value} · {t.xirr}" for t in r.types]
    for title, said in r.sections:
        lines += ["", title] + [f"  {line}" for line in said]
    return "\n".join(lines + ["", r.footer]) + "\n"


def _text(value: str) -> str:
    return escape(value, quote=False)


def _heading(title: str) -> str:
    return f'<h2 style="margin:0 0 8px;{_SERIF};font-size:21px;line-height:1.2;color:{_INK}">{_text(title)}</h2>'


def _block(content: str) -> str:
    return f'<tr><td style="padding:22px 24px;border-top:1px solid {_LINE}">{content}</td></tr>'


def _goal_bar(g: GoalBar) -> str:
    # Two cells side by side; a cell of width 0 still takes space in some mail programs, so it is left out
    cell = '<td width="{:.1f}%" height="10" bgcolor="{}" style="height:10px;font-size:0;line-height:0">&nbsp;</td>'
    done = round(g.pct, 1)
    cells = "".join(cell.format(width, colour) for width, colour in ((done, _GOLD), (100 - done, _SOFT)) if width > 0)
    small = f"font-size:14px;color:{_GREY}"
    return (
        f'<table {_TABLE}><tr>'
        f'<td style="padding-bottom:8px;color:{_INK}"><b>All goals together</b></td>'
        f'<td align="right" style="padding-bottom:8px;color:{_INK}"><b>{g.pct:.1f}%</b></td></tr></table>'
        f'<table {_TABLE} style="border-radius:5px;overflow:hidden"><tr>{cells}</tr></table>'
        f'<table {_TABLE}><tr><td style="padding-top:8px;{small}">{_text(g.held)}</td>'
        f'<td align="right" style="padding-top:8px;{small}">{_text(g.left)}</td></tr></table>'
    )


def _types(rows: list[TypeRow]) -> str:
    def cells(values: tuple, tag: str, style: str) -> str:
        return "<tr>" + "".join(
            f'<{tag} align="{"left" if i == 0 else "right"}" style="padding:10px 0 10px {0 if i == 0 else 10}px;{style}">{_text(v)}</{tag}>'
            for i, v in enumerate(values)) + "</tr>"
    head = cells(("Type", "Invested", "Current value", "XIRR"), "th", f"font-size:13px;font-weight:400;color:{_GREY}")
    body = "".join(cells((t.label, t.invested, t.value, t.xirr), "td", f"font-size:14px;color:{_INK};border-top:1px solid {_LINE}")
                   for t in rows)
    return f'<table width="100%" cellpadding="0" cellspacing="0" border="0">{head}{body}</table>'


def as_html(r: Report) -> str:
    change = (f'<p style="margin:10px 0 0;font-size:15px;color:{_LOSS if r.fell else _GAIN}">{_text(r.change[0].upper() + r.change[1:])}</p>'
              if r.change else "")
    blocks = [f'<tr><td style="padding:26px 24px 22px"><p style="margin:0;font-size:15px;color:{_GREY}">Net worth, {_text(r.month)}</p>'
              f'<p style="margin:6px 0 0;{_SERIF};font-size:38px;line-height:1.1;color:{_INK}">{_text(r.net_worth)}</p>{change}</td></tr>']
    if r.goals:
        blocks.append(_block(_goal_bar(r.goals)))
    blocks.append(_block(_heading("By type") + _types(r.types)))
    for title, said in r.sections:
        blocks.append(_block(_heading(title) + "".join(
            f'<p style="margin:0;padding:6px 0;font-size:15px;line-height:1.5;color:{_INK}">{_text(line)}</p>' for line in said)))
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'</head><body style="margin:0;padding:0;background:{_PAGE}"><table {_TABLE} bgcolor="{_PAGE}"><tr>'
        f'<td align="center" style="padding:20px 10px;{_SANS}">'
        f'<table {_TABLE} bgcolor="{_CARD}" style="max-width:640px;text-align:left;border:1px solid {_LINE};border-radius:14px">'
        f'{"".join(blocks)}</table>'
        f'<p style="margin:16px 0 0;font-size:13px;color:{_GREY}">{_text(r.footer)}</p></td></tr></table></body></html>\n'
    )
