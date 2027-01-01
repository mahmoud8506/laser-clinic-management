# -*- coding: utf-8 -*-
"""إرسال إيميلات النظام عبر SMTP (Gmail + App Password)."""
import smtplib, ssl
from email.message import EmailMessage
from email.utils import formataddr


def cfg(conn):
    rows = conn.execute("SELECT key,value FROM settings").fetchall()
    return {r[0]: r[1] for r in rows}


def send(conn, to_addr, subject, body, attachments=None, html=None, inline=None):
    """يرجع (status, detail). status: sent / failed / skipped."""
    recips = [x.strip() for x in str(to_addr or '').replace(';', ',').split(',') if x.strip()]
    if not recips:
        return 'skipped', 'مفيش إيميل للمستلم'
    c = cfg(conn)
    host = c.get('smtp_host') or 'smtp.gmail.com'
    port = int(c.get('smtp_port') or 465)
    user = c.get('smtp_user') or ''
    pwd = c.get('smtp_pass') or ''
    sender = c.get('smtp_from') or user
    name = c.get('center_name') or 'عيادات كاندلز'
    if c.get('email_enabled') != '1' or not user or not pwd:
        return 'skipped', 'إعدادات الإيميل مش مكتملة'
    msg = EmailMessage()
    msg['Subject'] = subject
    msg['From'] = formataddr((name, sender))
    msg['To'] = ', '.join(recips)
    msg.set_content(body)
    if html:
        msg.add_alternative(html, subtype='html')
        html_part = msg.get_payload()[-1]
        for cid, data, mime in (inline or []):
            maintype, _, subtype = mime.partition('/')
            html_part.add_related(data, maintype=maintype or 'image', subtype=subtype or 'png',
                                  cid='<%s>' % cid, filename='%s.png' % cid, disposition='inline')
    for name, data, mime in (attachments or []):
        maintype, _, subtype = mime.partition('/')
        msg.add_attachment(data, maintype=maintype, subtype=subtype or 'octet-stream', filename=name)
    try:
        ctx = ssl.create_default_context()
        mode = (c.get('smtp_tls') or '').strip().lower()
        if mode not in ('ssl', 'starttls'):
            mode = 'ssl' if port == 465 else 'starttls'
        if mode == 'ssl':
            with smtplib.SMTP_SSL(host, port, context=ctx, timeout=25) as s:
                s.login(user, pwd)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=25) as s:
                s.starttls(context=ctx)
                s.login(user, pwd)
                s.send_message(msg)
        return 'sent', ''
    except Exception as e:
        return 'failed', type(e).__name__


def test(conn, to_addr):
    return send(conn, to_addr, 'رسالة تجربة من %s' % (cfg(conn).get('center_name') or 'النظام'),
                'لو وصلتك الرسالة دي، إعدادات الإيميل شغالة صح.')
