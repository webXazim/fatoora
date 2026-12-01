from apps.accounts.services import _build_otp_html, _build_notification_html, _render_string


def test_docs_otp_uses_its_own_logo_and_one_copyable_code():
    html = _build_otp_html({"heading": "Verify your email", "body_text": "Your verification code is 012345. Enter it in CS Fatoora."}, code="012345", context={"expiry_minutes": 7, "brand_logo_url": "https://example.com/cs-notes-logo.png"})
    assert "https://docs.crescentsphere.com/email-assets/docs.png" in html
    assert "cs-notes-logo" not in html
    assert html.count("012345") == 1
    assert "7 minutes" in html
    assert "display:flex" not in html and "inline-flex" not in html


def test_notification_copy_is_escaped_once_and_cannot_change_the_template():
    body = _render_string("Hello {{ name }}", {"name": 'A & B <img src=x> {{origin}}'})
    html = _build_notification_html({"heading": "Account update", "body_text": body, "action_url": "javascript:alert(1)", "action_label": "Open"}, {})
    assert 'A &amp; B &lt;img src=x&gt; {{origin}}' in html
    assert '&amp;amp;' not in html
    assert 'href="javascript:' not in html
    assert '/email-assets/docs.png' in html
