"""Safe import of regulatory-office inboxes into the platform mailbox.

Inbound email is evidence and an enquiry channel only.  This module never
approves licences, changes professional records, marks payments complete, or
sends messages on behalf of staff.
"""

from __future__ import annotations

import email
import imaplib
import os
import re
import ssl
from dataclasses import dataclass
from datetime import timezone as datetime_timezone
from email.header import decode_header, make_header
from email.utils import parseaddr, parsedate_to_datetime
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.dashboard.access import is_medical_board_staff, is_nursing_council_staff, is_system_admin

from .models import (
    EnquiryMailboxState,
    EnquiryMessage,
    EnquiryMessageAttachment,
    EnquiryThread,
    InboundEmailMailbox,
    InboundEmailMessage,
    Notification,
)


MAX_IMPORT_MESSAGES = 100
MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024
ALLOWED_ATTACHMENT_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg", ".doc", ".docx", ".xls", ".xlsx"}


class InboundEmailError(RuntimeError):
    pass


@dataclass
class ParsedEmail:
    message_id: str
    in_reply_to: str
    sender_name: str
    sender_email: str
    subject: str
    received_at: object
    body: str
    attachments: list[dict]


def _decode_header(value):
    try:
        return str(make_header(decode_header(value or ""))).strip()
    except (UnicodeError, ValueError):
        return str(value or "").strip()


def _safe_filename(value, fallback="attachment"):
    filename = Path(str(value or fallback)).name.strip()
    filename = re.sub(r"[^A-Za-z0-9._ -]+", "_", filename)
    return filename[:255] or fallback


def _body_text(message):
    plain_parts = []
    html_parts = []
    parts = message.walk() if message.is_multipart() else [message]
    for part in parts:
        if part.get_content_disposition() == "attachment":
            continue
        content_type = part.get_content_type()
        if content_type not in {"text/plain", "text/html"}:
            continue
        payload = part.get_payload(decode=True)
        if payload is None:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            text = payload.decode(charset, errors="replace")
        except LookupError:
            text = payload.decode("utf-8", errors="replace")
        if content_type == "text/plain":
            plain_parts.append(text)
        else:
            html_parts.append(re.sub(r"<[^>]+>", " ", text))
    return "\n".join(plain_parts or html_parts).strip()[:20000] or "(No readable message body was supplied.)"


def parse_inbound_email(raw_email):
    message = email.message_from_bytes(raw_email)
    sender_name, sender_email = parseaddr(_decode_header(message.get("From")))
    received_at = None
    try:
        received_at = parsedate_to_datetime(message.get("Date"))
        if received_at and received_at.tzinfo is None:
            received_at = received_at.replace(tzinfo=datetime_timezone.utc)
    except (TypeError, ValueError, IndexError):
        pass

    attachments = []
    for part in message.walk():
        filename = part.get_filename()
        if not filename or part.get_content_disposition() not in {"attachment", "inline"}:
            continue
        filename = _safe_filename(_decode_header(filename))
        extension = Path(filename).suffix.lower()
        payload = part.get_payload(decode=True) or b""
        if extension not in ALLOWED_ATTACHMENT_EXTENSIONS or len(payload) > MAX_ATTACHMENT_BYTES:
            continue
        attachments.append({
            "filename": filename,
            "content_type": part.get_content_type() or "application/octet-stream",
            "payload": payload,
        })

    return ParsedEmail(
        message_id=str(message.get("Message-ID") or "").strip()[:998],
        in_reply_to=str(message.get("In-Reply-To") or "").strip()[:998],
        sender_name=_decode_header(sender_name)[:255],
        sender_email=str(sender_email or "").strip().lower()[:254],
        subject=_decode_header(message.get("Subject"))[:255] or "Nursing Council email enquiry",
        received_at=received_at,
        body=_body_text(message),
        attachments=attachments[:5],
    )


def _service_user():
    User = get_user_model()
    user, _ = User.objects.get_or_create(
        username="nursing_council_inbox",
        defaults={
            "first_name": "Nursing Council",
            "last_name": "Inbox",
            "email": "nursing_council@health.gov.pg",
            "role": "viewer",
            "is_active": False,
        },
    )
    return user


def _staff_recipients(office):
    User = get_user_model()
    recipients = []
    for user in User.objects.filter(role__in=("admin", "registrar", "reviewer"), is_active=True):
        if is_system_admin(user):
            recipients.append(user)
        elif office == "nursing" and is_nursing_council_staff(user):
            recipients.append(user)
        elif office == "medical" and is_medical_board_staff(user):
            recipients.append(user)
    return recipients


def _thread_for_reply(mailbox, parsed):
    if not parsed.in_reply_to:
        return None
    imported = (
        InboundEmailMessage.objects.filter(mailbox=mailbox, message_id=parsed.in_reply_to)
        .select_related("thread")
        .first()
    )
    return imported.thread if imported else None


def _create_routed_email(mailbox, uid, parsed):
    with transaction.atomic():
        existing = InboundEmailMessage.objects.filter(mailbox=mailbox, imap_uid=str(uid)).first()
        if existing:
            return existing, False

        actor = _service_user()
        thread = _thread_for_reply(mailbox, parsed)
        if thread is None:
            thread = EnquiryThread.objects.create(
                subject=parsed.subject,
                office=mailbox.office,
                created_by=actor,
                recipient_name=parsed.sender_name,
                recipient_email=parsed.sender_email,
                delivery_channel="office",
                status="open",
            )
        message = EnquiryMessage.objects.create(
            thread=thread,
            sender=actor,
            body=(
                f"External email received from {parsed.sender_name or parsed.sender_email or 'Unknown sender'} "
                f"via {mailbox.email_address}.\n\n{parsed.body}"
            ),
        )
        for attachment in parsed.attachments:
            stored = EnquiryMessageAttachment.objects.create(
                message=message,
                original_filename=attachment["filename"],
                content_type=attachment["content_type"],
                file_size=len(attachment["payload"]),
            )
            stored.file.save(attachment["filename"], ContentFile(attachment["payload"]), save=True)

        inbound = InboundEmailMessage.objects.create(
            mailbox=mailbox,
            imap_uid=str(uid),
            message_id=parsed.message_id,
            in_reply_to=parsed.in_reply_to,
            sender_name=parsed.sender_name,
            sender_email=parsed.sender_email,
            subject=parsed.subject,
            received_at=parsed.received_at,
            thread=thread,
            routed_message=message,
            status="routed",
        )
        for user in _staff_recipients(mailbox.office):
            EnquiryMailboxState.objects.get_or_create(user=user, thread=thread)
            Notification.objects.create(
                user=user,
                subject=f"New external {mailbox.get_office_display()} email: {parsed.subject}",
                message=(
                    f"From: {parsed.sender_name or parsed.sender_email or 'Unknown sender'}\n"
                    f"Inbox: {mailbox.email_address}\n\n{parsed.body[:1000]}"
                ),
            )
        return inbound, True


def sync_mailbox(mailbox, *, limit=MAX_IMPORT_MESSAGES, client_factory=None):
    """Poll one mailbox and route unseen messages. No outgoing mail is sent."""
    if not mailbox.is_active:
        raise InboundEmailError(f"Mailbox {mailbox.email_address} is inactive.")
    password = os.environ.get(mailbox.password_env_var, "")
    if not password:
        raise InboundEmailError(f"Secret {mailbox.password_env_var} is not configured.")
    client_factory = client_factory or imaplib.IMAP4_SSL
    client = None
    imported = 0
    skipped = 0
    try:
        client = client_factory(mailbox.imap_host, mailbox.imap_port, ssl_context=ssl.create_default_context())
        result, _ = client.login(mailbox.imap_username or mailbox.email_address, password)
        if result != "OK":
            raise InboundEmailError("IMAP login was not accepted.")
        result, _ = client.select(mailbox.mailbox_name, readonly=True)
        if result != "OK":
            raise InboundEmailError(f"IMAP mailbox {mailbox.mailbox_name} could not be opened.")
        result, data = client.uid("search", None, "ALL")
        if result != "OK":
            raise InboundEmailError("IMAP search failed.")
        # Process the oldest not-yet-routed messages first.  This drains a
        # backlog safely across multiple runs instead of repeatedly examining
        # only the newest messages and potentially starving older enquiries.
        uids = (data[0] or b"").split()
        known = set(
            InboundEmailMessage.objects.filter(mailbox=mailbox, imap_uid__in=[uid.decode() for uid in uids]).values_list("imap_uid", flat=True)
        )
        pending_uids = [uid for uid in uids if uid.decode() not in known]
        for uid_bytes in pending_uids[:max(1, min(int(limit), MAX_IMPORT_MESSAGES))]:
            uid = uid_bytes.decode()
            if uid in known:
                skipped += 1
                continue
            result, raw_data = client.uid("fetch", uid, "(RFC822)")
            if result != "OK" or not raw_data or not raw_data[0]:
                raise InboundEmailError(f"IMAP message {uid} could not be read.")
            raw_email = raw_data[0][1]
            parsed = parse_inbound_email(raw_email)
            try:
                _inbound, created = _create_routed_email(mailbox, uid, parsed)
                imported += int(created)
            except IntegrityError:
                skipped += 1
        mailbox.last_synced_at = timezone.now()
        mailbox.last_error = ""
        mailbox.save(update_fields=["last_synced_at", "last_error", "updated_at"])
        return {"mailbox": mailbox.email_address, "imported": imported, "skipped": skipped}
    except Exception as exc:
        mailbox.last_error = str(exc)[:4000]
        mailbox.save(update_fields=["last_error", "updated_at"])
        if isinstance(exc, InboundEmailError):
            raise
        raise InboundEmailError(str(exc)) from exc
    finally:
        if client is not None:
            try:
                client.logout()
            except Exception:
                pass
