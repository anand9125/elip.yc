"""L1: the shared email layout and which sender the settings choose."""

from __future__ import annotations

from app.core.config import Settings
from app.core.email import (
    ConsoleEmailSender,
    SmtpEmailSender,
    get_email_sender,
    make_email_sender,
)
from app.core.email_layout import (
    Action,
    Code,
    EmailLayout,
    Item,
    Paragraph,
    layout_message,
    product_name,
    render_layout,
)


def _layout() -> EmailLayout:
    return EmailLayout(
        title="Your sign-in code",
        preheader="It expires soon",
        blocks=[
            Paragraph("Enter this <code>:"),
            Code("123456"),
            Item("Engineer at Acme", ["Remote · Fit"], "See the match", "https://x.test/m/1", 1),
        ],
        action=Action("Open", "https://x.test/sign-in"),
        footer="Ignore it if you did not ask.",
        footer_link=Action("Stop these emails", "https://x.test/stop"),
        product_name="Kith",
    )


def test_layout_has_html_and_a_text_alternative_that_say_the_same() -> None:
    html, text = render_layout(_layout())
    assert html.startswith("<!doctype html>")
    assert "prefers-color-scheme: dark" in html and 'name="color-scheme"' in html
    assert "Enter this &lt;code&gt;:" in html  # escaped
    for part in ("123456", "Engineer at Acme", "https://x.test/sign-in", "https://x.test/stop"):
        assert part in html and part in text
    assert "1. Engineer at Acme" in text and "   See it: https://x.test/m/1" in text
    assert "Kith" in html and "Kith" in text
    assert "<div" not in text and "Enter this <code>:" in text


def test_product_name_comes_from_config() -> None:
    assert product_name(Settings(public_name="Somename")) == "Somename"


def test_layout_message_carries_both_parts() -> None:
    msg = layout_message(_layout(), to="a@example.org", subject="s", tags={"kind": "k"})
    assert msg.html and msg.text and msg.tags == {"kind": "k"}


def test_an_explicit_provider_wins_and_tests_use_the_console() -> None:
    assert isinstance(
        make_email_sender(Settings(app_env="development", email_provider="console")),
        ConsoleEmailSender,
    )
    assert isinstance(
        make_email_sender(Settings(app_env="development", email_provider="smtp")),
        SmtpEmailSender,
    )
    # Whatever .env says, the app's own sender in tests only writes to the log.
    get_email_sender.cache_clear()
    assert isinstance(get_email_sender(), ConsoleEmailSender)
