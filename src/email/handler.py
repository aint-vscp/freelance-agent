"""
Email Handler Module.
Provides IMAP/SMTP integration for reading and sending emails.
"""

import asyncio
import json
import smtplib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Optional, Any
import logging

from imap_tools import MailBox, AND, OR
from imap_tools.message import MailMessage

from src.config import AppSettings, SecureCredentialStore

logger = logging.getLogger(__name__)


@dataclass
class EmailMessage:
    """Represents an email message."""
    uid: str
    subject: str
    sender: str
    sender_name: str
    recipients: list[str]
    date: datetime
    body_text: str
    body_html: str
    attachments: list[dict] = field(default_factory=list)
    is_read: bool = False
    flags: list[str] = field(default_factory=list)
    
    def to_dict(self) -> dict:
        """Convert to dictionary for serialization."""
        return {
            "uid": self.uid,
            "subject": self.subject,
            "sender": self.sender,
            "sender_name": self.sender_name,
            "recipients": self.recipients,
            "date": self.date.isoformat(),
            "body_text": self.body_text[:1000],  # Truncate for storage
            "is_read": self.is_read,
        }


@dataclass
class ParsedEmailIntent:
    """AI-parsed email intent and extracted data."""
    intent_type: str  # meeting_request, question, complaint, follow_up, etc.
    urgency: str      # low, medium, high, critical
    key_entities: dict[str, Any] = field(default_factory=dict)
    suggested_action: str = ""
    extracted_dates: list[str] = field(default_factory=list)
    sentiment: str = "neutral"
    summary: str = ""


class EmailClient:
    """
    IMAP/SMTP email client for reading and sending emails.
    Uses imap_tools for simplified IMAP operations.
    """
    
    def __init__(self, settings: Optional[AppSettings] = None):
        self.settings = settings or AppSettings.load()
        self._mailbox: Optional[MailBox] = None
    
    def _get_password(self) -> Optional[str]:
        """Retrieve email password from secure storage."""
        return SecureCredentialStore.get_email_password()
    
    @property
    def is_configured(self) -> bool:
        """Check if email is configured."""
        return bool(
            self.settings.email.email_address
            and self.settings.email.imap_server
            and self._get_password()
        )
    
    def connect_imap(self) -> MailBox:
        """Connect to IMAP server."""
        if not self.is_configured:
            raise ValueError("Email not configured. Please run onboarding.")
        
        password = self._get_password()
        if not password:
            raise ValueError("Email password not found in secure storage.")
        
        mailbox = MailBox(self.settings.email.imap_server)
        mailbox.login(
            self.settings.email.email_address,
            password,
            initial_folder="INBOX",
        )
        return mailbox
    
    def fetch_emails(
        self,
        folder: str = "INBOX",
        limit: int = 50,
        unread_only: bool = False,
        since_hours: int = 24,
    ) -> list[EmailMessage]:
        """
        Fetch emails from the mailbox.
        
        Args:
            folder: Mail folder to fetch from.
            limit: Maximum number of emails to fetch.
            unread_only: Only fetch unread emails.
            since_hours: Only fetch emails from the last N hours.
        
        Returns:
            List of EmailMessage objects.
        """
        try:
            with self.connect_imap() as mailbox:
                mailbox.folder.set(folder)
                
                # Build criteria
                since_date = datetime.now() - timedelta(hours=since_hours)
                
                if unread_only:
                    criteria = AND(seen=False, date_gte=since_date.date())
                else:
                    criteria = AND(date_gte=since_date.date())
                
                messages = []
                for msg in mailbox.fetch(criteria, limit=limit, reverse=True):
                    messages.append(self._convert_message(msg))
                
                return messages
                
        except Exception as e:
            logger.error(f"Failed to fetch emails: {e}")
            raise
    
    def fetch_unread(self, limit: int = 20) -> list[EmailMessage]:
        """Fetch unread emails."""
        return self.fetch_emails(unread_only=True, limit=limit)
    
    def _convert_message(self, msg: MailMessage) -> EmailMessage:
        """Convert imap_tools message to EmailMessage."""
        attachments = []
        for att in msg.attachments:
            attachments.append({
                "filename": att.filename,
                "content_type": att.content_type,
                "size": len(att.payload) if att.payload else 0,
            })
        
        return EmailMessage(
            uid=str(msg.uid),
            subject=msg.subject or "(No Subject)",
            sender=msg.from_ or "",
            sender_name=msg.from_values.name if msg.from_values else "",
            recipients=[str(r) for r in (msg.to or [])],
            date=msg.date or datetime.now(),
            body_text=msg.text or "",
            body_html=msg.html or "",
            attachments=attachments,
            is_read="\\Seen" in (msg.flags or []),
            flags=list(msg.flags or []),
        )
    
    def mark_as_read(self, uid: str, folder: str = "INBOX") -> bool:
        """Mark an email as read."""
        try:
            with self.connect_imap() as mailbox:
                mailbox.folder.set(folder)
                mailbox.flag([uid], "\\Seen", True)
                return True
        except Exception as e:
            logger.error(f"Failed to mark email as read: {e}")
            return False
    
    def send_email(
        self,
        to: list[str],
        subject: str,
        body_text: str,
        body_html: Optional[str] = None,
        cc: Optional[list[str]] = None,
        bcc: Optional[list[str]] = None,
        attachments: Optional[list[Path]] = None,
        reply_to: Optional[str] = None,
    ) -> bool:
        """
        Send an email via SMTP.
        
        Args:
            to: List of recipient email addresses.
            subject: Email subject.
            body_text: Plain text body.
            body_html: Optional HTML body.
            cc: Optional CC recipients.
            bcc: Optional BCC recipients.
            attachments: Optional list of file paths to attach.
            reply_to: Optional reply-to address.
        
        Returns:
            True if sent successfully.
        """
        if not self.is_configured:
            raise ValueError("Email not configured.")
        
        password = self._get_password()
        if not password:
            raise ValueError("Email password not found.")
        
        # Build message
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = self.settings.email.email_address
        msg["To"] = ", ".join(to)
        
        if cc:
            msg["Cc"] = ", ".join(cc)
        if reply_to:
            msg["Reply-To"] = reply_to
        
        # Add body
        msg.attach(MIMEText(body_text, "plain"))
        if body_html:
            msg.attach(MIMEText(body_html, "html"))
        
        # Add attachments
        if attachments:
            for file_path in attachments:
                if file_path.exists():
                    with open(file_path, "rb") as f:
                        part = MIMEApplication(f.read(), Name=file_path.name)
                        part["Content-Disposition"] = f'attachment; filename="{file_path.name}"'
                        msg.attach(part)
        
        # Build recipient list
        all_recipients = list(to)
        if cc:
            all_recipients.extend(cc)
        if bcc:
            all_recipients.extend(bcc)
        
        # Send
        try:
            with smtplib.SMTP(self.settings.email.smtp_server, self.settings.email.smtp_port) as server:
                server.starttls()
                server.login(self.settings.email.email_address, password)
                server.sendmail(
                    self.settings.email.email_address,
                    all_recipients,
                    msg.as_string(),
                )
            
            logger.info(f"Email sent to {', '.join(to)}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to send email: {e}")
            raise


class EmailAnalyzer:
    """
    Analyzes emails using the LocalBrain LLM to extract intent and information.
    """
    
    ANALYSIS_PROMPT = """Analyze the following email and extract structured information.

Email Subject: {subject}
From: {sender}
Date: {date}
Body:
{body}

---

Please analyze this email and respond with a JSON object containing:
{{
    "intent_type": "<one of: meeting_request, question, complaint, follow_up, inquiry, proposal, thank_you, confirmation, general>",
    "urgency": "<one of: low, medium, high, critical>",
    "sentiment": "<one of: positive, neutral, negative>",
    "summary": "<brief 1-2 sentence summary>",
    "suggested_action": "<what action should be taken>",
    "extracted_dates": ["<any dates/times mentioned>"],
    "key_entities": {{
        "people": ["<names mentioned>"],
        "organizations": ["<companies/orgs mentioned>"],
        "amounts": ["<any monetary amounts>"],
        "deadlines": ["<any deadlines>"]
    }}
}}

Respond ONLY with the JSON object, no additional text."""
    
    def __init__(self, brain=None):
        """
        Initialize the email analyzer.
        
        Args:
            brain: LocalBrain instance for LLM analysis.
        """
        self._brain = brain
    
    @property
    def brain(self):
        """Lazy load brain if not provided."""
        if self._brain is None:
            from src.core.brain import LocalBrain
            self._brain = LocalBrain()
        return self._brain
    
    async def analyze_email(self, email: EmailMessage) -> ParsedEmailIntent:
        """
        Analyze an email to extract intent and key information.
        
        Args:
            email: EmailMessage to analyze.
        
        Returns:
            ParsedEmailIntent with extracted information.
        """
        # Prepare the prompt
        prompt = self.ANALYSIS_PROMPT.format(
            subject=email.subject,
            sender=f"{email.sender_name} <{email.sender}>",
            date=email.date.strftime("%Y-%m-%d %H:%M"),
            body=email.body_text[:2000],  # Limit body length
        )
        
        try:
            # Initialize brain if needed
            if not self.brain.is_ready:
                await self.brain.initialize()
            
            response = await self.brain.think(
                prompt=prompt,
                task_type="email_parsing",
                temperature=0.3,  # Lower temperature for structured output
            )
            
            # Parse JSON response
            content = response.content.strip()
            
            # Try to extract JSON from response
            if "```json" in content:
                content = content.split("```json")[1].split("```")[0]
            elif "```" in content:
                content = content.split("```")[1].split("```")[0]
            
            data = json.loads(content)
            
            return ParsedEmailIntent(
                intent_type=data.get("intent_type", "general"),
                urgency=data.get("urgency", "medium"),
                sentiment=data.get("sentiment", "neutral"),
                summary=data.get("summary", ""),
                suggested_action=data.get("suggested_action", ""),
                extracted_dates=data.get("extracted_dates", []),
                key_entities=data.get("key_entities", {}),
            )
            
        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse LLM response as JSON: {e}")
            # Return basic analysis
            return ParsedEmailIntent(
                intent_type="general",
                urgency="medium",
                summary=f"Email from {email.sender}: {email.subject}",
            )
        except Exception as e:
            logger.error(f"Email analysis failed: {e}")
            raise
    
    async def is_meeting_request(self, email: EmailMessage) -> tuple[bool, ParsedEmailIntent]:
        """
        Check if an email is a meeting request.
        
        Returns:
            Tuple of (is_meeting_request, parsed_intent)
        """
        intent = await self.analyze_email(email)
        is_meeting = intent.intent_type in ("meeting_request", "calendar")
        return is_meeting, intent
    
    async def draft_response(
        self,
        email: EmailMessage,
        intent: ParsedEmailIntent,
        context: Optional[str] = None,
    ) -> str:
        """
        Draft a response to an email.
        
        Args:
            email: Original email.
            intent: Parsed intent from analysis.
            context: Optional additional context (e.g., available times).
        
        Returns:
            Draft response text.
        """
        prompt = f"""Draft a professional response to this email.

Original Email:
Subject: {email.subject}
From: {email.sender_name} <{email.sender}>
Body: {email.body_text[:1000]}

Analysis:
- Intent: {intent.intent_type}
- Urgency: {intent.urgency}
- Summary: {intent.summary}
- Suggested Action: {intent.suggested_action}

{f"Additional Context: {context}" if context else ""}

Please draft a concise, professional response. Do not include subject line or signature - just the body of the response."""
        
        if not self.brain.is_ready:
            await self.brain.initialize()
        
        response = await self.brain.think(
            prompt=prompt,
            task_type="default",
            temperature=0.7,
        )
        
        return response.content.strip()
