"""Outlook / Microsoft Graph email configuration, OAuth, preview, dry-run and send logs."""
from __future__ import annotations

import base64
import re
import secrets
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path
from urllib.parse import quote, urlencode

import httpx

from .. import config as app_config
from .. import db
from ..security import decrypt_text, encrypt_text
from ..util import dumps, loads, now_iso, parse_date, today
from . import tasks as task_service
from .reports import REPORT_TYPES, run_report_generation

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
GRAPH_BASE = "https://graph.microsoft.com/v1.0"
SCOPES = "offline_access User.Read Mail.Send"
AUTH_BASE = "https://login.microsoftonline.com"
PROVIDER_LABELS = {
    "graph": "Microsoft Graph（Outlook / Microsoft 365）",
    "smtp": "SMTP 邮箱（QQ / 163 / 企业邮箱）",
}
SMTP_SECURITY_OPTIONS = ("ssl", "starttls", "none")

DEFAULT_SUBJECT = "供应链运营{report_type}报告 - {period_label}"
DEFAULT_BODY = (
    "各位好：\n\n附件为 {report_title}（统计周期：{period_label}），生成时间：{generated_at}。\n\n"
    "核心摘要：\n{summary}\n\n本邮件由供应链运营数据分析平台自动生成，请查收。\n\n{company}"
)


def _norm_list(v) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):
        items = re.split(r"[,;，；\s]+", v.strip())
    elif isinstance(v, (list, tuple)):
        items = [str(x).strip() for x in v]
    else:
        items = []
    out = []
    for x in items:
        if x and x not in out:
            out.append(x)
    return out


def validate_emails(items: list[str], field: str = "收件人") -> list[str]:
    bad = [x for x in items if not EMAIL_RE.match(x)]
    if bad:
        raise ValueError(f"{field}邮箱格式不正确：{', '.join(bad)}")
    return items


def get_config_row(conn) -> dict:
    row = conn.execute("SELECT * FROM email_config WHERE id=1").fetchone()
    if not row:
        raise RuntimeError("邮件配置初始化失败")
    return dict(row)


def get_token_row(conn) -> dict:
    row = conn.execute("SELECT * FROM email_tokens WHERE id=1").fetchone()
    return dict(row) if row else {}


def _provider(cfg: dict) -> str:
    p = str(cfg.get("provider") or "graph").strip().lower()
    return p if p in PROVIDER_LABELS else "graph"


def _effective_sender(cfg: dict, provider: str | None = None) -> str:
    p = provider or _provider(cfg)
    sender = str(cfg.get("sender_email") or "").strip()
    if not sender and p == "smtp":
        sender = str(cfg.get("smtp_username") or "").strip()
    return sender


def _smtp_port_value(value) -> int:
    try:
        port = int(value)
    except Exception:
        raise ValueError("SMTP 端口必须是 1-65535 的整数")
    if not (1 <= port <= 65535):
        raise ValueError("SMTP 端口必须是 1-65535 的整数")
    return port


def email_capabilities(conn) -> dict:
    c = get_config_row(conn)
    t = get_token_row(conn)
    provider = _provider(c)
    effective_sender = _effective_sender(c, provider)
    reasons = []
    if provider == "smtp":
        try:
            port_ok = bool(c.get("smtp_port")) and 1 <= int(c.get("smtp_port")) <= 65535
        except Exception:
            port_ok = False
        configured = bool(
            str(c.get("smtp_host") or "").strip()
            and port_ok
            and str(c.get("smtp_username") or "").strip()
            and c.get("smtp_password_enc")
        )
        connected = configured
        if not configured:
            missing = []
            if not str(c.get("smtp_host") or "").strip():
                missing.append("SMTP 服务器")
            if not port_ok:
                missing.append("SMTP 端口")
            if not str(c.get("smtp_username") or "").strip():
                missing.append("SMTP 账号")
            if not c.get("smtp_password_enc"):
                missing.append("SMTP 授权码")
            reasons.append("未填写完整的 SMTP 配置：" + "、".join(missing))
        if c["dry_run"]:
            reasons.append("当前为 dry-run 演练模式")
        if not c["real_send_enabled"]:
            reasons.append("未开启真实发送开关")
        if not effective_sender:
            reasons.append("未填写发件邮箱")
        can_real = bool(configured and not c["dry_run"] and c["real_send_enabled"] and effective_sender)
        account_email = str(c.get("smtp_username") or "").strip() or None
        token_status = "configured" if configured else "not_configured"
        token_scope = "SMTP AUTH"
        token_error = None
        expires_at = None
    else:
        configured = bool(c.get("tenant_id") and c.get("client_id") and c.get("client_secret_enc"))
        connected = t.get("status") == "connected" and bool(t.get("refresh_token_enc") or t.get("access_token_enc"))
        can_real = bool(configured and connected and not c["dry_run"] and c["real_send_enabled"] and effective_sender)
        if not configured:
            reasons.append("未填写租户 ID / 客户端 ID / 客户端密钥")
        if not connected:
            reasons.append("尚未完成 Outlook 授权连接")
        if c["dry_run"]:
            reasons.append("当前为 dry-run 演练模式")
        if not c["real_send_enabled"]:
            reasons.append("未开启真实发送开关")
        if not effective_sender:
            reasons.append("未填写发件邮箱")
        account_email = t.get("account_email")
        token_status = t.get("status")
        token_scope = t.get("scope")
        token_error = t.get("error")
        expires_at = t.get("expires_at")
    return {
        "provider": provider,
        "provider_label": PROVIDER_LABELS[provider],
        "configured": configured,
        "connected": connected,
        "dry_run": bool(c["dry_run"]),
        "real_send_enabled": bool(c["real_send_enabled"]),
        "can_real_send": can_real,
        "real_send_blockers": reasons,
        "mode": "real" if can_real else "dry_run",
        "account_email": account_email,
        "sender_email": effective_sender,
        "token_status": token_status,
        "token_error": token_error,
        "expires_at": expires_at,
    }


def get_email_config(conn=None) -> dict:
    own = conn is None
    conn = conn or db.get_connection()
    try:
        c = get_config_row(conn)
        caps = email_capabilities(conn)
        provider = caps["provider"]
        token_row = get_token_row(conn)
        if provider == "smtp":
            token_payload = {
                "status": "configured" if caps["configured"] else "not_configured",
                "account_email": c.get("smtp_username") or "",
                "connected_at": c.get("updated_at") if caps["configured"] else None,
                "expires_at": None,
                "scope": "SMTP AUTH",
            }
        else:
            token_payload = {
                "status": (token_row.get("status") or "not_configured"),
                "account_email": (token_row.get("account_email") or ""),
                "connected_at": token_row.get("connected_at"),
                "expires_at": token_row.get("expires_at"),
                "scope": token_row.get("scope"),
            }
        return {
            "ok": True,
            "config": {
                "dry_run": bool(c["dry_run"]),
                "real_send_enabled": bool(c["real_send_enabled"]),
                "sender_email": c.get("sender_email") or "",
                "sender_name": c.get("sender_name") or "",
                "provider": provider,
                "provider_label": PROVIDER_LABELS[provider],
                "tenant_id": c.get("tenant_id") or "",
                "client_id": c.get("client_id") or "",
                "client_secret_set": bool(c.get("client_secret_enc")),
                "redirect_uri": c.get("redirect_uri") or (app_config.public_base_url() + "/api/email/auth/callback"),
                "smtp_host": c.get("smtp_host") or "",
                "smtp_port": int(c.get("smtp_port") or 465),
                "smtp_security": (c.get("smtp_security") or "ssl"),
                "smtp_username": c.get("smtp_username") or "",
                "smtp_password_set": bool(c.get("smtp_password_enc")),
                "allowed_recipients": loads(c.get("allowed_recipients_json"), []),
                "default_recipients": loads(c.get("default_recipients_json"), []),
                "default_cc": loads(c.get("default_cc_json"), []),
                "subject_template": c.get("subject_template") or DEFAULT_SUBJECT,
                "body_template": c.get("body_template") or DEFAULT_BODY,
                "test_recipient": c.get("test_recipient") or "",
                "updated_at": c.get("updated_at"),
            },
            "capabilities": caps,
            "token": token_payload,
        }
    finally:
        if own:
            conn.close()


def update_email_config(payload: dict) -> dict:
    with db.connect() as conn:
        c = get_config_row(conn)
        mapping = {
            "provider": "provider", "sender_email": "sender_email", "sender_name": "sender_name",
            "tenant_id": "tenant_id", "client_id": "client_id", "redirect_uri": "redirect_uri",
            "smtp_host": "smtp_host", "smtp_username": "smtp_username",
            "smtp_security": "smtp_security", "test_recipient": "test_recipient",
            "subject_template": "subject_template", "body_template": "body_template",
        }
        sets = []
        vals = []
        for key, col in mapping.items():
            if key in payload and payload[key] is not None:
                v = str(payload[key]).strip()
                if key == "provider":
                    v = v.lower()
                    if v not in PROVIDER_LABELS:
                        raise ValueError("发送方式仅支持 graph 或 smtp")
                if key == "smtp_security":
                    v = v.lower() or "ssl"
                    if v not in SMTP_SECURITY_OPTIONS:
                        raise ValueError("SMTP 加密方式仅支持 ssl / starttls / none")
                sets.append(f"{col}=?")
                vals.append(v)
        if "smtp_port" in payload and payload["smtp_port"] not in (None, ""):
            port = _smtp_port_value(payload["smtp_port"])
            sets.append("smtp_port=?")
            vals.append(port)
        for key, col in [("dry_run", "dry_run"), ("real_send_enabled", "real_send_enabled")]:
            if key in payload:
                sets.append(f"{col}=?")
                vals.append(1 if payload[key] else 0)
        for key, col in [
            ("allowed_recipients", "allowed_recipients_json"),
            ("default_recipients", "default_recipients_json"),
            ("default_cc", "default_cc_json"),
        ]:
            if key in payload:
                items = validate_emails(_norm_list(payload[key]), key)
                sets.append(f"{col}=?")
                vals.append(dumps(items))
        if payload.get("client_secret"):
            sets.append("client_secret_enc=?")
            vals.append(encrypt_text(str(payload["client_secret"]).strip()))
        if payload.get("smtp_password"):
            sets.append("smtp_password_enc=?")
            vals.append(encrypt_text(str(payload["smtp_password"]).strip()))
        if not sets:
            return get_email_config(conn)
        sets.append("updated_at=?")
        vals.append(now_iso())
        vals.append(1)
        conn.execute(f"UPDATE email_config SET {', '.join(sets)} WHERE id=?", vals)
        conn.commit()
    return get_email_config()


def _cleanup_states(conn):
    conn.execute("DELETE FROM oauth_states WHERE expires_at < ?", (now_iso(),))


def build_auth_url() -> dict:
    with db.connect() as conn:
        c = get_config_row(conn)
        if _provider(c) != "graph":
            raise ValueError("当前发送方式为 SMTP 邮箱，无需 Outlook 授权；请先测试 SMTP 连接")
        if not c.get("tenant_id") or not c.get("client_id") or not c.get("client_secret_enc"):
            raise ValueError("请先配置租户 ID、客户端 ID 和客户端密钥（client secret）后再授权")
        _cleanup_states(conn)
        state = secrets.token_urlsafe(24)
        now = datetime.now(timezone.utc)
        conn.execute(
            "INSERT INTO oauth_states(state, created_at, expires_at) VALUES(?, ?, ?)",
            (state, now.isoformat(), (now + timedelta(minutes=10)).isoformat()),
        )
        conn.commit()
        redirect_uri = c.get("redirect_uri") or (app_config.public_base_url() + "/api/email/auth/callback")
        params = {
            "client_id": c["client_id"],
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "response_mode": "query",
            "scope": SCOPES,
            "state": state,
            "prompt": "select_account",
        }
        url = f"{AUTH_BASE}/{quote(c['tenant_id'])}/oauth2/v2.0/authorize?{urlencode(params)}"
        return {"auth_url": url, "state": state, "redirect_uri": redirect_uri, "expires_in_seconds": 600}


def _token_url(tenant_id: str) -> str:
    return f"{AUTH_BASE}/{quote(tenant_id)}/oauth2/v2.0/token"


def _save_token_response(conn, cfg: dict, tok: dict, account_email: str | None = None) -> None:
    now = datetime.now(timezone.utc)
    expires_at = (now + timedelta(seconds=int(tok.get("expires_in", 3600)) - 60)).isoformat()
    old = get_token_row(conn)
    access_enc = encrypt_text(tok.get("access_token")) if tok.get("access_token") else old.get("access_token_enc")
    refresh_enc = encrypt_text(tok.get("refresh_token")) if tok.get("refresh_token") else old.get("refresh_token_enc")
    conn.execute(
        """UPDATE email_tokens SET access_token_enc=?, refresh_token_enc=?, expires_at=?,
           account_email=?, scope=?, connected_at=COALESCE(connected_at, ?), status='connected', error=NULL, updated_at=?
           WHERE id=1""",
        (
            access_enc, refresh_enc, expires_at,
            account_email or old.get("account_email") or cfg.get("sender_email") or "",
            tok.get("scope") or old.get("scope") or SCOPES,
            now_iso(), now_iso(),
        ),
    )


def _graph_me_email(access_token: str) -> str | None:
    try:
        r = httpx.get(f"{GRAPH_BASE}/me?$select=mail,userPrincipalName", headers={"Authorization": f"Bearer {access_token}"}, timeout=15)
        if r.status_code == 200:
            data = r.json()
            return data.get("mail") or data.get("userPrincipalName")
    except Exception:
        return None
    return None


def handle_oauth_callback(code: str | None, state: str | None, error: str | None = None) -> dict:
    with db.connect() as conn:
        if error:
            conn.execute("UPDATE email_tokens SET status='error', error=?, updated_at=? WHERE id=1", (f"授权被拒绝或失败：{error}"[:300], now_iso()))
            conn.commit()
            raise ValueError(f"Outlook 授权失败：{error}")
        if not code or not state:
            raise ValueError("缺少授权 code 或 state 参数")
        row = conn.execute("SELECT * FROM oauth_states WHERE state=?", (state,)).fetchone()
        if not row:
            raise ValueError("授权 state 无效或已使用，请重新发起授权")
        if row["expires_at"] < now_iso():
            conn.execute("DELETE FROM oauth_states WHERE state=?", (state,))
            conn.commit()
            raise ValueError("授权 state 已过期，请重新发起授权")
        conn.execute("DELETE FROM oauth_states WHERE state=?", (state,))
        c = get_config_row(conn)
        secret = decrypt_text(c.get("client_secret_enc"))
        if not secret:
            raise ValueError("客户端密钥解密失败，请重新保存配置")
        redirect_uri = c.get("redirect_uri") or (app_config.public_base_url() + "/api/email/auth/callback")
        data = {
            "client_id": c["client_id"],
            "client_secret": secret,
            "code": code,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
            "scope": SCOPES,
        }
        try:
            r = httpx.post(_token_url(c["tenant_id"]), data=data, timeout=20)
        except Exception as e:
            conn.execute("UPDATE email_tokens SET status='error', error=?, updated_at=? WHERE id=1", (f"网络请求失败：{e}"[:300], now_iso()))
            conn.commit()
            raise ValueError(f"连接 Microsoft 登录服务失败：{e}")
        if r.status_code >= 400:
            msg = r.text[:300]
            try:
                j = r.json()
                msg = j.get("error_description") or j.get("error") or msg
            except Exception:
                pass
            conn.execute("UPDATE email_tokens SET status='error', error=?, updated_at=? WHERE id=1", (msg[:300], now_iso()))
            conn.commit()
            raise ValueError(f"获取 Outlook 授权令牌失败：{msg}")
        tok = r.json()
        email = _graph_me_email(tok.get("access_token", "")) if tok.get("access_token") else None
        _save_token_response(conn, c, tok, email)
        conn.commit()
        t = get_token_row(conn)
        return {"ok": True, "status": "connected", "account_email": t.get("account_email"), "expires_at": t.get("expires_at")}


def disconnect_email() -> dict:
    with db.connect() as conn:
        conn.execute(
            "UPDATE email_tokens SET access_token_enc=NULL, refresh_token_enc=NULL, expires_at=NULL, account_email=NULL, status='not_configured', error=NULL, connected_at=NULL, updated_at=? WHERE id=1",
            (now_iso(),),
        )
        conn.execute("UPDATE email_config SET real_send_enabled=0, dry_run=1, updated_at=? WHERE id=1", (now_iso(),))
        conn.commit()
    return get_email_config(conn=None)


def refresh_access_token(conn) -> str:
    c = get_config_row(conn)
    t = get_token_row(conn)
    refresh = decrypt_text(t.get("refresh_token_enc"))
    if not refresh:
        raise ValueError("尚未连接 Outlook 或缺少 refresh token")
    secret = decrypt_text(c.get("client_secret_enc"))
    if not secret:
        raise ValueError("客户端密钥缺失，请重新配置")
    data = {
        "client_id": c["client_id"], "client_secret": secret, "refresh_token": refresh,
        "grant_type": "refresh_token", "scope": SCOPES,
    }
    try:
        r = httpx.post(_token_url(c["tenant_id"]), data=data, timeout=20)
    except Exception as e:
        conn.execute("UPDATE email_tokens SET status='error', error=?, updated_at=? WHERE id=1", (f"刷新令牌网络失败：{e}"[:300], now_iso()))
        conn.commit()
        raise ValueError(f"刷新 Outlook 令牌失败：{e}")
    if r.status_code >= 400:
        msg = r.text[:300]
        try:
            j = r.json()
            msg = j.get("error_description") or j.get("error") or msg
        except Exception:
            pass
        conn.execute("UPDATE email_tokens SET status='error', error=?, updated_at=? WHERE id=1", (msg[:300], now_iso()))
        conn.commit()
        raise ValueError(f"刷新 Outlook 令牌失败：{msg}")
    tok = r.json()
    _save_token_response(conn, c, tok)
    conn.commit()
    return tok.get("access_token") or ""


def get_valid_access_token(conn) -> str:
    t = get_token_row(conn)
    access = decrypt_text(t.get("access_token_enc"))
    expires = t.get("expires_at")
    need_refresh = True
    if access and expires:
        try:
            exp = datetime.fromisoformat(expires)
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            need_refresh = datetime.now(timezone.utc) >= exp - timedelta(seconds=120)
        except Exception:
            need_refresh = True
    if need_refresh:
        return refresh_access_token(conn)
    return access


def _parse_recipients(v) -> list[str]:
    return _norm_list(v)


def _render(template: str, ctx: dict) -> str:
    out = template or ""
    for k, v in ctx.items():
        out = out.replace("{" + k + "}", str(v))
    return out


def _report_context(conn, report_row: dict, cfg: dict) -> tuple[dict, dict]:
    if report_row["status"] != "success":
        # try generating on demand for pending/failed reports
        run_report_generation(conn, report_row["id"])
        report_row = dict(conn.execute("SELECT * FROM reports WHERE id=?", (report_row["id"],)).fetchone())
    summary = loads(report_row.get("summary_json"), {})
    lines = summary.get("summary_lines") or []
    report_type_label = REPORT_TYPES.get(report_row["report_type"], report_row["report_type"])
    ctx = {
        "report_type": report_type_label,
        "report_title": report_row.get("title") or f"供应链运营{report_type_label}报告",
        "period_label": report_row.get("period_label") or f"{report_row['period_start']} ~ {report_row['period_end']}",
        "generated_at": summary.get("generated_at") or report_row.get("updated_at") or now_iso(),
        "summary": "\n".join(f"• {x}" for x in lines) if lines else "（详见附件报告）",
        "company": cfg.get("sender_name") or "供应链运营数据分析平台",
    }
    return report_row, ctx


def _check_allowed(cfg: dict, recipients: list[str], cc: list[str]):
    allowed = loads(cfg.get("allowed_recipients_json"), [])
    if allowed:
        blocked = [x for x in recipients + cc if x not in allowed]
        if blocked:
            raise ValueError(f"以下收件人不在白名单允许列表中，已阻止发送：{', '.join(blocked)}")


def _smtp_credentials(cfg: dict) -> tuple[str, str, str, int, str]:
    host = str(cfg.get("smtp_host") or "").strip()
    username = str(cfg.get("smtp_username") or "").strip()
    password = decrypt_text(cfg.get("smtp_password_enc"))
    port = _smtp_port_value(cfg.get("smtp_port") or 465)
    security = str(cfg.get("smtp_security") or "ssl").strip().lower()
    if security not in SMTP_SECURITY_OPTIONS:
        security = "ssl"
    if not host:
        raise ValueError("未配置 SMTP 服务器")
    if not username:
        raise ValueError("未配置 SMTP 账号")
    if not password:
        raise ValueError("SMTP 授权码未配置或无法解密，请重新填写授权码")
    return host, username, password, port, security


def _smtp_open_connection(cfg: dict):
    host, _username, _password, port, security = _smtp_credentials(cfg)
    timeout = 60
    try:
        if security == "ssl":
            server = smtplib.SMTP_SSL(host, port, timeout=timeout, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(host, port, timeout=timeout)
            server.ehlo()
            if security == "starttls":
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
    except Exception as e:
        raise ValueError(f"连接 SMTP 服务器失败（{host}:{port}/{security}）：{e}")
    return server


def _smtp_friendly_error(e: Exception) -> str:
    if isinstance(e, smtplib.SMTPAuthenticationError):
        return "SMTP 认证失败：请检查邮箱账号和授权码是否正确（QQ 邮箱必须填写 SMTP 授权码，不是 QQ 登录密码）"
    if isinstance(e, smtplib.SMTPRecipientsRefused):
        return f"SMTP 服务器拒绝收件人：{e}"
    if isinstance(e, smtplib.SMTPSenderRefused):
        return f"SMTP 服务器拒绝发件人：{e}"
    if isinstance(e, smtplib.SMTPConnectError):
        return f"SMTP 连接失败：{e}"
    if isinstance(e, smtplib.SMTPServerDisconnected):
        return f"SMTP 服务器断开连接：{e}"
    if isinstance(e, (TimeoutError, OSError)):
        return f"SMTP 网络错误或超时：{e}"
    return str(e)


def _smtp_test_connection(cfg: dict) -> str:
    server = None
    try:
        server = _smtp_open_connection(cfg)
        _host, username, password, _port, _security = _smtp_credentials(cfg)
        server.login(username, password)
        try:
            server.noop()
        except Exception:
            pass
        return username
    except Exception as e:
        raise ValueError(f"SMTP 连接测试失败：{_smtp_friendly_error(e)}")
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass


def _smtp_send_message(cfg: dict, recipients: list[str], cc: list[str], subject: str, body: str,
                       attachment_path: str, attachment_name: str) -> str:
    host, username, password, _port, _security = _smtp_credentials(cfg)
    sender = _effective_sender(cfg, "smtp")
    if not sender:
        raise ValueError("未填写发件邮箱")
    sender_name = str(cfg.get("sender_name") or "").strip()
    msg = EmailMessage()
    msg["From"] = formataddr((sender_name, sender)) if sender_name else sender
    msg["To"] = ", ".join(recipients)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = subject or "供应链运营报告"
    msg["Date"] = formatdate(localtime=True)
    message_id = make_msgid(domain=sender.split("@")[-1] if "@" in sender else None)
    msg["Message-ID"] = message_id
    msg.set_content(body or "")
    msg.add_alternative(_text_to_html(body or ""), subtype="html")
    path = Path(attachment_path)
    if not path.exists():
        raise ValueError("报告附件文件不存在")
    msg.add_attachment(
        path.read_bytes(),
        maintype="application",
        subtype="vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=attachment_name or path.name or "report.xlsx",
    )
    server = None
    try:
        server = _smtp_open_connection(cfg)
        server.login(username, password)
        envelope_to = list(dict.fromkeys(list(recipients) + list(cc)))
        refused = server.send_message(msg, from_addr=sender, to_addrs=envelope_to)
        if refused:
            raise RuntimeError(f"部分收件人被 SMTP 服务器拒收：{', '.join(refused.keys())}")
        return message_id
    except Exception as e:
        raise RuntimeError(_smtp_friendly_error(e))
    finally:
        if server is not None:
            try:
                server.quit()
            except Exception:
                try:
                    server.close()
                except Exception:
                    pass


def test_email_connection() -> dict:
    with db.connect() as conn:
        caps = email_capabilities(conn)
        cfg = get_config_row(conn)
        provider = caps["provider"]
        if provider == "smtp":
            if not caps["configured"]:
                raise ValueError("请先完成 SMTP 配置（服务器、端口、账号、授权码）")
            account_email = _smtp_test_connection(cfg)
            return {
                "ok": True, "provider": "smtp", "provider_label": PROVIDER_LABELS["smtp"],
                "account_email": account_email, "mode": caps["mode"], "capabilities": caps,
            }
        if not caps["configured"]:
            raise ValueError("请先完成邮件应用配置（租户 ID、客户端 ID、客户端密钥）")
        if not caps["connected"]:
            raise ValueError("尚未完成 Outlook 授权连接")
        token = get_valid_access_token(conn)
        try:
            r = httpx.get(
                "https://graph.microsoft.com/v1.0/me?$select=mail,userPrincipalName",
                headers={"Authorization": f"Bearer {token}"}, timeout=15,
            )
        except Exception as e:
            raise ValueError(f"连接 Microsoft Graph 失败：{e}")
        if r.status_code >= 400:
            raise ValueError(f"Graph 校验失败：HTTP {r.status_code} {r.text[:200]}")
        data = r.json()
        return {
            "ok": True, "provider": "graph", "provider_label": PROVIDER_LABELS["graph"],
            "account_email": data.get("mail") or data.get("userPrincipalName"),
            "mode": caps["mode"], "capabilities": caps,
        }


def preview_email(payload: dict) -> dict:
    with db.connect() as conn:
        report_id = payload.get("report_id")
        if not report_id:
            raise ValueError("请选择要发送的报告")
        row = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            raise ValueError("报告不存在")
        cfg = get_config_row(conn)
        row, ctx = _report_context(conn, dict(row), cfg)
        recipients = _parse_recipients(payload.get("recipients")) or loads(cfg.get("default_recipients_json"), [])
        cc = _parse_recipients(payload.get("cc")) if "cc" in payload and payload.get("cc") is not None else loads(cfg.get("default_cc_json"), [])
        subject_tpl = payload.get("subject_template") or cfg.get("subject_template") or DEFAULT_SUBJECT
        body_tpl = payload.get("body_template") or cfg.get("body_template") or DEFAULT_BODY
        warnings = []
        if not recipients:
            warnings.append("尚未填写收件人")
        else:
            try:
                validate_emails(recipients, "收件人")
            except ValueError as e:
                warnings.append(str(e))
        try:
            validate_emails(cc, "抄送")
        except ValueError as e:
            warnings.append(str(e))
        caps = email_capabilities(conn)
        return {
            "ok": True,
            "report": {
                "id": row["id"], "title": row.get("title"), "report_type": row["report_type"],
                "period_start": row["period_start"], "period_end": row["period_end"],
                "period_label": row.get("period_label"), "file_name": row.get("file_name"),
                "file_size": row.get("file_size"), "status": row["status"],
            },
            "recipients": recipients, "cc": cc,
            "subject": _render(subject_tpl, ctx),
            "body": _render(body_tpl, ctx),
            "attachment": {"file_name": row.get("file_name"), "file_size": row.get("file_size")},
            "mode": caps["mode"],
            "dry_run": caps["dry_run"],
            "provider": caps["provider"],
            "provider_label": caps["provider_label"],
            "capabilities": caps,
            "is_simulated": bool(summary_flag(conn, row)),
            "warnings": warnings,
        }


def summary_flag(conn, report_row) -> bool:
    return bool(report_row.get("has_simulated"))


def create_email_send(payload: dict) -> dict:
    with db.connect() as conn:
        report_id = payload.get("report_id")
        if not report_id:
            raise ValueError("请选择要发送的报告")
        report = conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
        if not report:
            raise ValueError("报告不存在")
        report = dict(report)
        cfg = get_config_row(conn)
        caps = email_capabilities(conn)
        is_test = bool(payload.get("is_test"))
        recipients = _parse_recipients(payload.get("recipients"))
        if is_test:
            test_to = (cfg.get("test_recipient") or "").strip()
            if test_to:
                recipients = validate_emails([test_to], "测试收件人")
            elif not recipients:
                raise ValueError("未配置测试收件人，请先填写测试收件人邮箱或指定收件人")
        if not recipients:
            recipients = loads(cfg.get("default_recipients_json"), [])
        if not recipients:
            raise ValueError("请填写收件人邮箱")
        validate_emails(recipients, "收件人")
        cc = _parse_recipients(payload.get("cc")) if payload.get("cc") is not None else loads(cfg.get("default_cc_json"), [])
        validate_emails(cc, "抄送")
        _check_allowed(cfg, recipients, cc)
        if not report.get("file_path"):
            run_report_generation(conn, report_id)
            report = dict(conn.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone())
        if report["status"] != "success":
            raise ValueError("报告尚未生成成功，无法发送")
        report, ctx = _report_context(conn, report, cfg)
        subject_tpl = payload.get("subject_template") or cfg.get("subject_template") or DEFAULT_SUBJECT
        body_tpl = payload.get("body_template") or cfg.get("body_template") or DEFAULT_BODY
        subject = _render(subject_tpl, ctx)
        body = _render(body_tpl, ctx)
        if is_test:
            subject = f"[测试] {subject}"
        confirm_real = bool(payload.get("confirm_real_send"))
        real_intent = not caps["dry_run"] and bool(caps["real_send_enabled"])
        if real_intent:
            if not confirm_real:
                raise ValueError("真实发送邮件需要二次确认（confirm_real_send=true）")
            if not caps["can_real_send"]:
                raise ValueError("真实发送条件未满足：" + "；".join(caps["real_send_blockers"]))
            mode = "real"
        else:
            mode = "dry_run"
        idem = payload.get("idempotency_key")
        if idem:
            existing = conn.execute("SELECT * FROM email_logs WHERE idempotency_key=?", (idem,)).fetchone()
            if existing:
                return {"email_log": dict(existing), "idempotent_reused": True, "task": None}
        ts = now_iso()
        cur = conn.execute(
            """INSERT INTO email_logs(report_id, mode, status, recipients_json, cc_json, subject, body,
               attachment_name, is_test, confirmed, idempotency_key, created_at, updated_at)
               VALUES(?, ?, 'pending', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                report_id, mode, dumps(recipients), dumps(cc), subject, body, report.get("file_name"),
                1 if is_test else 0, 1 if confirm_real else 0, idem, ts, ts,
            ),
        )
        log_id = cur.lastrowid
        conn.commit()
        params = {
            "email_log_id": log_id, "report_id": report_id, "mode": mode, "provider": caps.get("provider"),
            "recipients": recipients, "cc": cc, "subject": subject, "body": body, "is_test": is_test,
        }
        task = task_service.submit(
            "email_send", f"{'测试发送' if is_test else '发送'}邮件：{subject[:60]}", params=params,
            idempotency_key=idem, result_ref=f"email_logs:{log_id}",
        )
        conn.execute("UPDATE email_logs SET task_id=? WHERE id=?", (task["id"], log_id))
        conn.commit()
        log = dict(conn.execute("SELECT * FROM email_logs WHERE id=?", (log_id,)).fetchone())
        log["recipients"] = loads(log.pop("recipients_json"), [])
        log["cc"] = loads(log.pop("cc_json"), [])
        return {"email_log": log, "task": task, "idempotent_reused": False}


def email_send_task(task_id: int, params: dict) -> dict:
    log_id = params["email_log_id"]
    conn = db.get_connection()
    try:
        row = conn.execute("SELECT * FROM email_logs WHERE id=?", (log_id,)).fetchone()
        if not row:
            raise ValueError("邮件发送记录不存在")
        row = dict(row)
        if row["status"] in ("sent", "dry_run"):
            return {"email_log_id": log_id, "status": row["status"], "reused": True}
        mode = params.get("mode") or row["mode"]
        conn.execute("UPDATE email_logs SET status='sending', error=NULL, updated_at=? WHERE id=?", (now_iso(), log_id))
        conn.commit()
        recipients = params.get("recipients") or loads(row.get("recipients_json"), [])
        cc = params.get("cc") or loads(row.get("cc_json"), [])
        if mode == "dry_run":
            simulated_id = "dry-run-" + secrets.token_hex(6)
            conn.execute(
                "UPDATE email_logs SET status='dry_run', graph_request_id=?, updated_at=? WHERE id=?",
                (simulated_id, now_iso(), log_id),
            )
            conn.commit()
            task_service.log(task_id, f"dry-run 完成：未实际发出邮件。收件人：{', '.join(recipients)}")
            return {"email_log_id": log_id, "status": "dry_run", "request_id": simulated_id}
        # real send
        report = conn.execute("SELECT * FROM reports WHERE id=?", (row["report_id"],)).fetchone()
        if not report:
            raise ValueError("报告不存在，无法发送")
        report = dict(report)
        path = report.get("file_path")
        from pathlib import Path
        if not path or not Path(path).exists():
            run_report_generation(conn, report["id"])
            report = dict(conn.execute("SELECT * FROM reports WHERE id=?", (row["report_id"],)).fetchone())
            path = report.get("file_path")
        if not path or not Path(path).exists():
            raise ValueError("报告附件文件不存在")
        cfg = get_config_row(conn)
        caps = email_capabilities(conn)
        if not caps["can_real_send"]:
            raise ValueError("真实发送条件未满足：" + "；".join(caps["real_send_blockers"]))
        if caps["provider"] == "smtp":
            subject = row.get("subject") or params.get("subject") or "供应链运营报告"
            body = row.get("body") or params.get("body") or ""
            attachment_name = row.get("attachment_name") or report.get("file_name") or "report.xlsx"
            try:
                message_id = _smtp_send_message(cfg, recipients, cc, subject, body, path, attachment_name)
            except Exception as e:
                err = str(e)[:500]
                conn.execute(
                    "UPDATE email_logs SET status='failed', error=?, updated_at=? WHERE id=?",
                    (err, now_iso(), log_id),
                )
                conn.commit()
                raise RuntimeError(f"SMTP 邮件发送失败：{err}")
            conn.execute(
                "UPDATE email_logs SET status='sent', graph_request_id=?, error=NULL, updated_at=? WHERE id=?",
                (message_id, now_iso(), log_id),
            )
            conn.commit()
            task_service.log(task_id, f"SMTP 真实发送成功，收件人：{', '.join(recipients)}，Message-ID：{message_id}")
            return {"email_log_id": log_id, "status": "sent", "request_id": message_id, "provider": "smtp"}
        token = get_valid_access_token(conn)
        content_b64 = base64.b64encode(Path(path).read_bytes()).decode("ascii")
        message = {
            "subject": row.get("subject") or params.get("subject") or "供应链运营报告",
            "body": {"contentType": "HTML", "content": _text_to_html(row.get("body") or params.get("body") or "")},
            "toRecipients": [{"emailAddress": {"address": a}} for a in recipients],
            "ccRecipients": [{"emailAddress": {"address": a}} for a in cc],
            "attachments": [{
                "@odata.type": "#microsoft.graph.fileAttachment",
                "name": row.get("attachment_name") or report.get("file_name") or "report.xlsx",
                "contentBytes": content_b64,
            }],
        }
        payload = {
            "message": message,
            "saveToSentItems": True,
        }
        sender = cfg.get("sender_email")
        if sender:
            payload["message"]["from"] = {"emailAddress": {"address": sender}}
        req_id = None
        last_err = None
        for attempt in range(2):
            try:
                r = httpx.post(
                    f"{GRAPH_BASE}/me/sendMail", json=payload,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                    timeout=60,
                )
            except Exception as e:
                last_err = f"网络错误：{e}"
                break
            req_id = r.headers.get("request-id") or r.headers.get("client-request-id")
            if r.status_code in (200, 202):
                conn.execute(
                    "UPDATE email_logs SET status='sent', graph_request_id=?, error=NULL, updated_at=? WHERE id=?",
                    (req_id, now_iso(), log_id),
                )
                conn.commit()
                task_service.log(task_id, f"Outlook 真实发送成功，收件人：{', '.join(recipients)}，Graph request-id：{req_id}")
                return {"email_log_id": log_id, "status": "sent", "request_id": req_id}
            body_text = r.text[:500]
            try:
                j = r.json()
                body_text = (j.get("error") or {}).get("message") or body_text
            except Exception:
                pass
            last_err = f"HTTP {r.status_code}: {body_text}"
            if r.status_code == 401 and attempt == 0:
                token = refresh_access_token(conn)
                continue
            break
        conn.execute(
            "UPDATE email_logs SET status='failed', error=?, graph_request_id=?, updated_at=? WHERE id=?",
            (last_err[:500], req_id, now_iso(), log_id),
        )
        conn.commit()
        raise RuntimeError(f"Outlook 邮件发送失败：{last_err}")
    finally:
        conn.close()


def _text_to_html(text: str) -> str:
    import html
    return "<div style=\"font-family:Segoe UI,Arial,sans-serif;font-size:14px;line-height:1.6\">" + html.escape(text).replace("\n", "<br>") + "</div>"


def list_email_logs(limit: int = 100) -> list[dict]:
    rows = db.query_all(
        """SELECT el.*, r.title AS report_title, r.report_type, r.period_label, r.file_name AS report_file_name
           FROM email_logs el LEFT JOIN reports r ON r.id=el.report_id
           ORDER BY el.id DESC LIMIT ?""",
        (limit,),
    )
    for r in rows:
        r["recipients"] = loads(r.pop("recipients_json"), [])
        r["cc"] = loads(r.pop("cc_json"), [])
    return rows


def retry_send_log(log_id: int) -> dict:
    with db.connect() as conn:
        log = conn.execute("SELECT * FROM email_logs WHERE id=?", (log_id,)).fetchone()
        if not log:
            raise ValueError("邮件记录不存在")
        log = dict(log)
        if log["status"] == "sent":
            raise ValueError("该邮件已发送成功，无需重试")
        if log["status"] == "sending":
            raise ValueError("该邮件正在发送中")
        if log["mode"] == "real" and not log.get("confirmed"):
            raise ValueError("该邮件未经真实发送确认，不能重试真实发送")
        conn.execute("UPDATE email_logs SET status='pending', error=NULL, updated_at=? WHERE id=?", (now_iso(), log_id))
        conn.commit()
        params = {
            "email_log_id": log_id, "report_id": log["report_id"], "mode": log["mode"],
            "recipients": loads(log.get("recipients_json"), []), "cc": loads(log.get("cc_json"), []),
            "subject": log.get("subject"), "body": log.get("body"), "is_test": bool(log.get("is_test")),
        }
        task = task_service.submit(
            "email_send", f"重试发送邮件：{(log.get('subject') or '')[:60]}", params=params,
            idempotency_key=None, result_ref=f"email_logs:{log_id}",
        )
        conn.execute("UPDATE email_logs SET task_id=? WHERE id=?", (task["id"], log_id))
        conn.commit()
        return {"email_log_id": log_id, "task": task}
