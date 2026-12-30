"""Unit tests for CP1-12: Portal SSR Jinja2 templates, static assets, CSP, size, and XSS."""

from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import jinja2
import pytest
from pydantic import HttpUrl, TypeAdapter

import swm
from swm.adapters.base import GrantAction, GrantMethod, ValidatedGrantTarget
from swm.core.errors import ErrorCode

SWM_PACKAGE_DIR = Path(swm.__file__).resolve().parent
TEMPLATE_DIR = SWM_PACKAGE_DIR / "templates" / "portal"
STATIC_DIR = SWM_PACKAGE_DIR / "static" / "portal"
PORTAL_CSS_PATH = STATIC_DIR / "portal.css"
GRANT_JS_PATH = STATIC_DIR / "grant_autosubmit.js"

MAX_PORTAL_PAYLOAD_BYTES = 150 * 1024  # NFR-10 / ADR-012: <= 150 KB
TEMPLATE_NAMES: tuple[str, ...] = (
    "base.html",
    "cp1_entry.html",
    "cp1_grant_post.html",
    "cp1_declined.html",
    "cp1_error.html",
)
XSS_PAYLOADS: tuple[str, ...] = (
    "<script>alert('xss')</script>",
    '"><img src=x onerror=alert(1)>',
    "' onmouseover='alert(1)",
    "javascript:alert(1)",
)


class _HtmlSecurityInspector(HTMLParser):
    """Parse rendered HTML to audit tags, scripts, styles, event handlers, and URLs."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[str] = []
        self.script_tags: list[tuple[dict[str, str | None], str]] = []
        self.style_tags: list[str] = []
        self.inline_style_attrs: list[str] = []
        self.event_handler_attrs: list[tuple[str, str]] = []
        self.url_attrs: list[tuple[str, str, str]] = []
        self.links: list[dict[str, str | None]] = []
        self.forms: list[dict[str, str | None]] = []
        self.inputs: list[dict[str, str | None]] = []
        self.buttons: list[dict[str, str | None]] = []
        self.anchors: list[dict[str, str | None]] = []
        self._in_script = False
        self._in_style = False
        self._current_script_attrs: dict[str, str | None] = {}
        self._script_chunks: list[str] = []
        self._style_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower_tag = tag.lower()
        self.tags.append(lower_tag)
        attr_map: dict[str, str | None] = {}
        for raw_name, raw_val in attrs:
            name = raw_name.lower()
            attr_map[name] = raw_val
            if name == "style" and raw_val is not None:
                self.inline_style_attrs.append(raw_val)
            if name.startswith("on"):
                self.event_handler_attrs.append((lower_tag, name))
            if name in {"href", "src", "action"} and raw_val is not None:
                self.url_attrs.append((lower_tag, name, raw_val))

        if lower_tag == "link":
            self.links.append(attr_map)
        elif lower_tag == "form":
            self.forms.append(attr_map)
        elif lower_tag == "input":
            self.inputs.append(attr_map)
        elif lower_tag == "button":
            self.buttons.append(attr_map)
        elif lower_tag == "a":
            self.anchors.append(attr_map)
        elif lower_tag == "script":
            self._in_script = True
            self._current_script_attrs = attr_map
            self._script_chunks = []
        elif lower_tag == "style":
            self._in_style = True
            self._style_chunks = []

    def handle_endtag(self, tag: str) -> None:
        lower_tag = tag.lower()
        if lower_tag == "script" and self._in_script:
            self.script_tags.append((self._current_script_attrs, "".join(self._script_chunks)))
            self._in_script = False
            self._current_script_attrs = {}
            self._script_chunks = []
        elif lower_tag == "style" and self._in_style:
            self.style_tags.append("".join(self._style_chunks))
            self._in_style = False
            self._style_chunks = []

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self._script_chunks.append(data)
        elif self._in_style:
            self._style_chunks.append(data)


def _inspect_html(html: str) -> _HtmlSecurityInspector:
    inspector = _HtmlSecurityInspector()
    inspector.feed(html)
    inspector.close()
    return inspector


def _build_env(*, strict: bool = False) -> jinja2.Environment:
    undefined_cls = jinja2.StrictUndefined if strict else jinja2.Undefined
    return jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=jinja2.select_autoescape(
            enabled_extensions=("html", "htm", "xml"),
            default_for_string=True,
            default=True,
        ),
        undefined=undefined_cls,
        trim_blocks=True,
        lstrip_blocks=True,
    )


def _sample_grant_action() -> GrantAction:
    url = TypeAdapter(HttpUrl).validate_python(
        "https://captive-2022.aio.cloudauth.net/cgi-bin/login"
    )
    target = ValidatedGrantTarget(host="captive-2022.aio.cloudauth.net", url=url)
    return GrantAction(
        method=GrantMethod.HTML_FORM_POST,
        target=target,
        fields={
            "cmd": "authenticate",
            "user": "attempt-ref-001",
            "password": "one-time-cred-value",
        },
        radius_expected=True,
    )


def _default_context(template_name: str) -> dict[str, Any]:
    if template_name == "base.html":
        return {
            "page_title": "CTIN Smart WiFi Portal",
            "ssid": "#CTIN-Lab-DemoBasic",
            "correlation_id": "corr-cp1-base-001",
        }
    if template_name == "cp1_entry.html":
        return {
            "ssid": "#CTIN-Lab-DemoBasic",
            "welcome_title": "Chao mung den voi CTIN Lab WiFi",
            "welcome_message": "Nhan Dong y de tiep tuc xac thuc truy cap Internet.",
            "terms_title": "Dieu khoan su dung WiFi",
            "terms_version": "v1",
            "terms_text": "Chi dung cho kiem thu phong Lab.",
            "attempt_id": "00000000-0000-4000-8000-000000000901",
            "attempt_token": "tok_test_128bit_random_value_0123456789",
            "csrf_token": "nonce123.sig456",
            "correlation_id": "corr-cp1-entry-001",
        }
    if template_name == "cp1_grant_post.html":
        action = _sample_grant_action()
        return {
            "ssid": "#CTIN-Lab-DemoBasic",
            "grant_action": action,
            "attempt_id": "00000000-0000-4000-8000-000000000901",
            "correlation_id": "corr-cp1-grant-001",
            "auto_submit": True,
        }
    if template_name == "cp1_declined.html":
        return {
            "ssid": "#CTIN-Lab-DemoBasic",
            "message_key": "portal.declined",
            "retry_allowed": True,
            "attempt_id": "00000000-0000-4000-8000-000000000901",
            "correlation_id": "corr-cp1-declined-001",
        }
    return {
        "ssid": "#CTIN-Lab-DemoBasic",
        "error_code": ErrorCode.FAIL_CLOSED.value,
        "http_status": 503,
        "message": "He thong xac thuc tam thoi gian doan.",
        "correlation_id": "corr-cp1-error-001",
    }


def test_portal_templates_and_static_assets_exist_and_avoid_unsafe_directives() -> None:
    assert TEMPLATE_DIR.is_dir()
    assert STATIC_DIR.is_dir()
    assert PORTAL_CSS_PATH.is_file()
    assert GRANT_JS_PATH.is_file()

    for name in TEMPLATE_NAMES:
        template_path = TEMPLATE_DIR / name
        assert template_path.is_file(), f"Missing template {name}"
        source = template_path.read_text(encoding="utf-8")
        assert "| safe" not in source
        assert "|safe" not in source
        assert "autoescape false" not in source.lower()

    css_source = PORTAL_CSS_PATH.read_text(encoding="utf-8")
    assert "@import" not in css_source.lower()
    assert "http://" not in css_source.lower()
    assert "https://" not in css_source.lower()
    assert "expression(" not in css_source.lower()

    js_source = GRANT_JS_PATH.read_text(encoding="utf-8")
    assert "eval(" not in js_source.lower()
    assert "innerhtml" not in js_source.lower()


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_templates_render_with_strict_undefined_and_minimal_context(template_name: str) -> None:
    strict_env = _build_env(strict=True)
    minimal_html = strict_env.get_template(template_name).render()
    assert "<!DOCTYPE html>" in minimal_html

    full_html = strict_env.get_template(template_name).render(**_default_context(template_name))
    assert "<!DOCTYPE html>" in full_html
    assert "/static/portal/portal.css" in full_html


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_portal_initial_payload_within_150kb_budget(template_name: str) -> None:
    env = _build_env(strict=True)
    html_bytes = len(
        env.get_template(template_name).render(**_default_context(template_name)).encode("utf-8")
    )
    css_bytes = PORTAL_CSS_PATH.stat().st_size
    js_bytes = GRANT_JS_PATH.stat().st_size if template_name == "cp1_grant_post.html" else 0
    total_bytes = html_bytes + css_bytes + js_bytes
    assert total_bytes <= MAX_PORTAL_PAYLOAD_BYTES


@pytest.mark.parametrize("template_name", TEMPLATE_NAMES)
def test_templates_comply_with_strict_csp_and_zero_inline_script(template_name: str) -> None:
    env = _build_env(strict=True)
    html = env.get_template(template_name).render(**_default_context(template_name))
    inspector = _inspect_html(html)

    assert not inspector.style_tags
    assert not inspector.inline_style_attrs
    assert not inspector.event_handler_attrs

    for link in inspector.links:
        href = link.get("href") or ""
        assert href.startswith("/static/portal/")

    for _, _, raw_url in inspector.url_attrs:
        assert not raw_url.strip().lower().startswith("javascript:")

    if template_name == "cp1_grant_post.html":
        assert len(inspector.script_tags) == 1
        attrs, body = inspector.script_tags[0]
        assert attrs.get("src") == "/static/portal/grant_autosubmit.js"
        assert body.strip() == ""
    else:
        assert not inspector.script_tags


def test_cp1_entry_template_renders_decision_form_tokens_and_cna_fallback() -> None:
    env = _build_env(strict=True)
    ctx = _default_context("cp1_entry.html")
    html = env.get_template("cp1_entry.html").render(**ctx)
    inspector = _inspect_html(html)

    assert len(inspector.forms) == 1
    assert inspector.forms[0].get("method") == "post"
    assert inspector.forms[0].get("action") == "/portal/decision"

    hidden_inputs = {
        item.get("name"): item.get("value")
        for item in inspector.inputs
        if item.get("type") == "hidden"
    }
    assert hidden_inputs["attempt_id"] == ctx["attempt_id"]
    assert hidden_inputs["attempt_token"] == ctx["attempt_token"]
    assert hidden_inputs["csrf_token"] == ctx["csrf_token"]

    decisions = {btn.get("value") for btn in inspector.buttons if btn.get("name") == "decision"}
    assert decisions == {"ACCEPT", "DECLINE"}
    assert not inspector.anchors


def test_cp1_grant_post_template_renders_https_form_and_rejects_non_https() -> None:
    env = _build_env(strict=True)
    ctx = _default_context("cp1_grant_post.html")
    html = env.get_template("cp1_grant_post.html").render(**ctx)
    inspector = _inspect_html(html)

    assert len(inspector.forms) == 1
    form = inspector.forms[0]
    assert form.get("id") == "swm-grant-form"
    assert form.get("method") == "post"
    assert form.get("action") == "https://captive-2022.aio.cloudauth.net/cgi-bin/login"
    assert form.get("data-autosubmit") == "true"

    hidden_inputs = {
        item.get("name"): item.get("value")
        for item in inspector.inputs
        if item.get("type") == "hidden"
    }
    assert hidden_inputs == {
        "cmd": "authenticate",
        "user": "attempt-ref-001",
        "password": "one-time-cred-value",
    }
    assert any(btn.get("type") == "submit" for btn in inspector.buttons)
    assert "<noscript>" in html
    assert "chỉ được mở sau khi hệ thống mạng xác nhận" in html

    # Fail-Closed: non-HTTPS / javascript: target must NOT render any grant form.
    for bad_url in (
        "http://captive-2022.aio.cloudauth.net/cgi-bin/login",
        "javascript:alert(1)",
        "",
    ):
        bad_html = env.get_template("cp1_grant_post.html").render(
            target={"url": bad_url},
            fields={"cmd": "authenticate"},
        )
        bad_inspector = _inspect_html(bad_html)
        assert not bad_inspector.forms
        assert not bad_inspector.script_tags
        assert "Fail-Closed" in bad_html


def test_cp1_declined_and_error_templates_render_fail_closed_info() -> None:
    env = _build_env(strict=True)

    declined_html = env.get_template("cp1_declined.html").render(
        **_default_context("cp1_declined.html")
    )
    declined_inspector = _inspect_html(declined_html)
    assert "Fail-Closed" in declined_html
    assert "portal.declined" in declined_html
    assert not declined_inspector.anchors

    error_html = env.get_template("cp1_error.html").render(
        error_code=ErrorCode.TOKEN_EXPIRED.value,
        http_status=403,
        message="Phien xac thuc da het han.",
        correlation_id="corr-expired-001",
    )
    assert "TOKEN_EXPIRED" in error_html
    assert "403" in error_html
    assert error_html.count("corr-expired-001") == 1
    assert "Fail-Closed" in error_html


@pytest.mark.parametrize("payload", XSS_PAYLOADS)
def test_all_templates_escape_xss_payloads(payload: str) -> None:
    env = _build_env(strict=True)
    contexts: dict[str, dict[str, Any]] = {
        "base.html": {
            "page_title": payload,
            "brand_name": payload,
            "ssid": payload,
            "correlation_id": payload,
        },
        "cp1_entry.html": {
            "ssid": payload,
            "welcome_title": payload,
            "welcome_message": payload,
            "terms_title": payload,
            "terms_version": payload,
            "terms_text": payload,
            "attempt_id": payload,
            "attempt_token": payload,
            "csrf_token": payload,
            "decision_action": payload,
            "correlation_id": payload,
        },
        "cp1_grant_post.html": {
            "ssid": payload,
            "target": {"url": f"https://captive-2022.aio.cloudauth.net/login?q={payload}"},
            "fields": {"user": payload, payload: payload},
            "submit_label": payload,
            "attempt_id": payload,
            "correlation_id": payload,
        },
        "cp1_declined.html": {
            "ssid": payload,
            "page_title": payload,
            "message": payload,
            "message_key": payload,
            "attempt_id": payload,
            "correlation_id": payload,
        },
        "cp1_error.html": {
            "ssid": payload,
            "page_title": payload,
            "message": payload,
            "guidance": payload,
            "error_code": payload,
            "correlation_id": payload,
        },
    }

    for template_name, ctx in contexts.items():
        rendered = env.get_template(template_name).render(**ctx)
        inspector = _inspect_html(rendered)

        assert "img" not in inspector.tags, f"Injected <img> in {template_name}"
        assert not inspector.event_handler_attrs, f"Injected event handler in {template_name}"
        for _, _, raw_url in inspector.url_attrs:
            assert not re.match(r"^\s*javascript:", raw_url, re.IGNORECASE)

        for attrs, body in inspector.script_tags:
            assert attrs.get("src") == "/static/portal/grant_autosubmit.js"
            assert body.strip() == ""


# ---------------------------------------------------------------------------
# Audit-Hardening Regression Tests (CP1-12)
# ---------------------------------------------------------------------------


def test_pyproject_declares_portal_package_data_for_docker_builds() -> None:
    import tomllib

    pyproject_path = Path(__file__).resolve().parents[2] / "backend" / "pyproject.toml"
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    package_data = data["tool"]["setuptools"]["package-data"]["swm"]
    assert "templates/**/*" in package_data
    assert "static/**/*" in package_data


def test_portal_url_guards_reject_backslash_external_and_malformed_urls() -> None:
    env = _build_env(strict=True)

    # cp1_entry.html: backslash, protocol-relative, and external https:// rejected
    for unsafe_url in (
        r"/\evil.com",
        "//evil.com",
        "https://evil.example/phish",
        "javascript:alert(1)",
    ):
        html = env.get_template("cp1_entry.html").render(
            decision_action=unsafe_url,
        )
        insp = _inspect_html(html)
        assert insp.forms[0].get("action") == "/portal/decision"
        assert not insp.anchors

    # cp1_grant_post.html: malformed/whitespace https URLs fail closed; HttpUrl object works
    for bad_https in (
        "https://",
        "https:///cgi-bin/login",
        "https://\\evil.com",
        "https://a.test/x y",
    ):
        grant_bad = env.get_template("cp1_grant_post.html").render(target={"url": bad_https})
        insp_bad = _inspect_html(grant_bad)
        assert not insp_bad.forms
        assert "Fail-Closed" in grant_bad

    valid_http_url = TypeAdapter(HttpUrl).validate_python(
        "https://captive-2022.aio.cloudauth.net/cgi-bin/login"
    )
    grant_ok = env.get_template("cp1_grant_post.html").render(
        target={"url": valid_http_url},
        static_prefix=r"/\evil.com",
    )
    insp_ok = _inspect_html(grant_ok)
    assert len(insp_ok.forms) == 1
    assert any(link.get("href") == "/static/portal/portal.css" for link in insp_ok.links)


def test_grant_autosubmit_js_uses_prototype_submit_and_non_empty_https_host() -> None:
    js_source = GRANT_JS_PATH.read_text(encoding="utf-8")
    assert "HTMLFormElement.prototype.submit.call(form)" in js_source
    assert "action.length > 8" in js_source
    assert "submitting" in js_source
    assert "disabled" in js_source
    assert "setTimeout" in js_source
    assert "pageshow" in js_source


def test_ui_wcag_and_fail_closed_html_hygiene() -> None:
    from swm.api.deps import create_portal_templates

    css_source = PORTAL_CSS_PATH.read_text(encoding="utf-8")
    assert "color: #4b5563;" in css_source
    assert ".btn-link" not in css_source

    base_source = (TEMPLATE_DIR / "base.html").read_text(encoding="utf-8")
    assert 'role="main"' not in base_source

    fail_closed_html = (
        Path(__file__).resolve().parents[2] / "infra" / "nginx" / "html" / "503-fail-closed.html"
    ).read_text(encoding="utf-8")
    assert '<meta name="referrer" content="no-referrer">' in fail_closed_html
    assert '<meta http-equiv="Cache-Control" content="no-store">' in fail_closed_html

    templates = create_portal_templates()
    assert templates.env.trim_blocks is True
    assert templates.env.lstrip_blocks is True
