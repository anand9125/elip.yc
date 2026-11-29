"""One shared look for every email: plain, readable, and fine in dark mode.

Build an email from simple blocks and get back the HTML and a text alternative
that say the same thing::

    html, text = render_layout(
        EmailLayout(
            title="Your sign-in code",
            preheader="It works once and expires in 10 minutes.",
            blocks=[Paragraph("Your code is:"), Code("123456")],
            action=Action("Open the sign-in page", "https://app.example/sign-in"),
            footer="If you did not ask for it, you can ignore this email.",
        )
    )

or use :func:`layout_message` to get a ready :class:`EmailMessage`. Company-side
emails can adopt it the same way; nothing here knows about any one email.

The product name comes from config (``PRODUCT_NAME`` when the setting exists,
else ``PUBLIC_NAME``); it is never written here. Every value is escaped.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from html import escape

from app.core.config import Settings, get_settings
from app.core.email import EmailMessage

# Light colours, then the dark-mode overrides. Kept to a few on purpose.
_CSS = """
body{margin:0;padding:0;background:#f6f6f4;color:#1f1f1f;}
.wrap{max-width:560px;margin:0 auto;padding:24px 16px;}
.card{background:#ffffff;border:1px solid #e4e4df;border-radius:8px;padding:24px;}
.brand{font-size:14px;font-weight:bold;letter-spacing:.02em;color:#3d3d3a;margin:0 0 16px;}
h1{font-size:20px;line-height:1.3;margin:0 0 12px;color:#1f1f1f;}
p{margin:0 0 12px;}
.muted{color:#5f5f5a;}
.item{border-top:1px solid #e4e4df;padding:12px 0 0;margin:12px 0 0;}
.item-title{font-weight:bold;font-size:16px;margin:0 0 2px;}
.code{font-family:Menlo,Consolas,monospace;font-size:28px;letter-spacing:6px;font-weight:bold;
background:#f0f0ec;border-radius:6px;padding:12px 16px;display:inline-block;margin:4px 0 16px;}
.btn{display:inline-block;background:#0f5f68;color:#ffffff !important;text-decoration:none;
padding:10px 18px;border-radius:6px;font-weight:bold;}
a{color:#0f5f68;}
.foot{font-size:12px;color:#6f6f6a;margin:16px 4px 0;}
@media (prefers-color-scheme: dark){
body{background:#161615 !important;color:#ececea !important;}
.card{background:#1f1f1e !important;border-color:#3a3a37 !important;}
.brand,h1{color:#ececea !important;}
.muted,.foot{color:#a9a9a3 !important;}
.item{border-color:#3a3a37 !important;}
.code{background:#2b2b29 !important;color:#ececea !important;}
.btn{background:#7cc7d0 !important;color:#0d2326 !important;}
a{color:#7cc7d0 !important;}
}
"""

_BODY_STYLE = (
    "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Arial,sans-serif;"
    "font-size:15px;line-height:1.5"
)


@dataclass(frozen=True)
class Paragraph:
    text: str
    muted: bool = False


@dataclass(frozen=True)
class Code:
    """A one-time code, big and easy to copy."""

    value: str


@dataclass(frozen=True)
class Item:
    """One entry in a list, such as a match in the digest."""

    title: str
    lines: Sequence[str] = ()
    link_label: str | None = None
    link_url: str | None = None
    number: int | None = None  # shown as "1." in the text version
    text_link_label: str = "See it"


@dataclass(frozen=True)
class Link:
    """A secondary link on a line of its own, such as "Say no"."""

    label: str
    url: str
    before: str = ""  # text before the link on the same line


@dataclass(frozen=True)
class Bullets:
    """A short list; ``heading`` is a line above it."""

    items: Sequence[str]
    heading: str | None = None


@dataclass(frozen=True)
class Action:
    label: str
    url: str


Block = Paragraph | Code | Item | Link | Bullets


@dataclass(frozen=True)
class EmailLayout:
    title: str
    blocks: Sequence[Block] = ()
    preheader: str | None = None  # the preview line most inboxes show
    action: Action | None = None
    footer: str | None = None
    # Optional link in the footer, such as "Stop these emails".
    footer_link: Action | None = None
    product_name: str | None = None  # default: from config


def product_name(settings: Settings | None = None) -> str:
    s = settings or get_settings()
    name = getattr(s, "product_name", None)
    return str(name) if name else s.public_name


def _html_block(block: Block) -> str:
    if isinstance(block, Paragraph):
        cls = ' class="muted"' if block.muted else ""
        return f"<p{cls}>{escape(block.text)}</p>"
    if isinstance(block, Code):
        return f'<div class="code">{escape(block.value)}</div>'
    if isinstance(block, Link):
        return (
            f'<p>{escape(block.before)}<a href="{escape(block.url)}">{escape(block.label)}</a></p>'
        )
    if isinstance(block, Bullets):
        head = (
            f'<p style="margin:0 0 4px"><strong>{escape(block.heading)}</strong></p>'
            if block.heading
            else ""
        )
        items = "".join(f'<li style="margin:0 0 4px">{escape(x)}</li>' for x in block.items)
        return f'{head}<ul style="margin:0 0 12px;padding-left:20px">{items}</ul>'
    lines = "".join(f'<p class="muted" style="margin:2px 0">{escape(x)}</p>' for x in block.lines)
    link = ""
    if block.link_url:
        label = escape(block.link_label or block.link_url)
        link = f'<p style="margin:6px 0 0"><a href="{escape(block.link_url)}">{label}</a></p>'
    return f'<div class="item"><p class="item-title">{escape(block.title)}</p>{lines}{link}</div>'


def _text_block(block: Block) -> str:
    if isinstance(block, Paragraph):
        return block.text
    if isinstance(block, Code):
        return f"    {block.value}"
    if isinstance(block, Link):
        return f"{block.before}{block.label}: {block.url}"
    if isinstance(block, Bullets):
        return "\n".join(
            ([block.heading] if block.heading else []) + [f"- {x}" for x in block.items]
        )
    head = f"{block.number}. {block.title}" if block.number is not None else block.title
    out = [head, *(f"   {x}" for x in block.lines)]
    if block.link_url:
        out.append(f"   {block.text_link_label}: {block.link_url}")
    return "\n".join(out)


def render_layout(layout: EmailLayout) -> tuple[str, str]:
    """(html, text) for the layout. The text says everything the HTML says."""
    name = layout.product_name or product_name()
    pre = ""
    if layout.preheader:
        pre = (
            '<div style="display:none;max-height:0;overflow:hidden;opacity:0">'
            f"{escape(layout.preheader)}</div>"
        )
    action = ""
    if layout.action:
        action = (
            f'<p style="margin:20px 0 4px"><a class="btn" href="{escape(layout.action.url)}">'
            f"{escape(layout.action.label)}</a></p>"
            f'<p class="muted" style="font-size:12px">Or open this link: '
            f'<a href="{escape(layout.action.url)}">{escape(layout.action.url)}</a></p>'
        )
    foot_parts = [escape(layout.footer)] if layout.footer else []
    if layout.footer_link:
        foot_parts.append(
            f'<a href="{escape(layout.footer_link.url)}">{escape(layout.footer_link.label)}</a>.'
        )
    footer = f'<p class="foot">{" ".join(foot_parts)}</p>' if foot_parts else ""
    html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta name="color-scheme" content="light dark">'
        '<meta name="supported-color-schemes" content="light dark">'
        f"<title>{escape(layout.title)}</title><style>{_CSS}</style></head>"
        f'<body style="{_BODY_STYLE}">{pre}<div class="wrap"><div class="card">'
        f'<p class="brand">{escape(name)}</p><h1>{escape(layout.title)}</h1>'
        + "".join(_html_block(b) for b in layout.blocks)
        + action
        + f"</div>{footer}</div></body></html>"
    )

    text_parts = [layout.title, ""]
    for block in layout.blocks:
        text_parts += [_text_block(block), ""]
    if layout.action:
        text_parts += [f"{layout.action.label}: {layout.action.url}", ""]
    text_parts.append("--")
    text_parts.append(name)
    if layout.footer:
        text_parts.append(layout.footer)
    if layout.footer_link:
        text_parts.append(f"{layout.footer_link.label}: {layout.footer_link.url}")
    return html, "\n".join(text_parts)


def layout_message(
    layout: EmailLayout,
    *,
    to: str,
    subject: str,
    tags: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
) -> EmailMessage:
    """A ready message in the shared layout, with the text alternative."""
    html, text = render_layout(layout)
    return EmailMessage(
        to=to, subject=subject, text=text, html=html, tags=tags or {}, headers=headers or {}
    )


__all__ = [
    "Action",
    "Block",
    "Bullets",
    "Code",
    "EmailLayout",
    "Item",
    "Link",
    "Paragraph",
    "layout_message",
    "product_name",
    "render_layout",
]
