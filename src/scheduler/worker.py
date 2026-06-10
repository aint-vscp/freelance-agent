"""
Background Scheduler Module.
Handles scheduled tasks like email checking and notifications.
"""

import asyncio
import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Callable, Any
import logging
import threading

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.interval import IntervalTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.events import EVENT_JOB_EXECUTED, EVENT_JOB_ERROR

try:
    from plyer import notification as plyer_notification
    PLYER_AVAILABLE = True
except ImportError:
    PLYER_AVAILABLE = False

from src.config import AppSettings, APP_DATA_DIR

logger = logging.getLogger(__name__)


class NotificationService:
    """
    Windows desktop notification service.
    Uses plyer for cross-platform notifications.
    """
    
    APP_ICON = None  # Path to app icon if available
    
    @classmethod
    def notify(
        cls,
        title: str,
        message: str,
        timeout: int = 10,
        app_name: str = "Freelance Auto-Agent",
    ) -> bool:
        """
        Show a Windows desktop notification.
        
        Args:
            title: Notification title.
            message: Notification message.
            timeout: Duration in seconds.
            app_name: Application name.
        
        Returns:
            True if notification was shown.
        """
        try:
            if PLYER_AVAILABLE:
                plyer_notification.notify(
                    title=title,
                    message=message,
                    app_name=app_name,
                    timeout=timeout,
                    app_icon=cls.APP_ICON,
                )
                return True
            else:
                # Fallback: Log the notification
                logger.info(f"Notification: {title} - {message}")
                return False
        except Exception as e:
            logger.error(f"Failed to show notification: {e}")
            return False
    
    @classmethod
    def notify_new_email(cls, sender: str, subject: str) -> bool:
        """Notify about a new email."""
        return cls.notify(
            title="New Email Received",
            message=f"From: {sender}\n{subject}",
        )
    
    @classmethod
    def notify_meeting_request(cls, client: str, proposed_time: str) -> bool:
        """Notify about a meeting request."""
        return cls.notify(
            title="Meeting Request",
            message=f"Client: {client}\nProposed: {proposed_time}",
        )
    
    @classmethod
    def notify_document_ready(cls, doc_name: str, doc_type: str) -> bool:
        """Notify that a document is ready."""
        return cls.notify(
            title="Document Generated",
            message=f"{doc_type}: {doc_name}",
        )
    
    @classmethod
    def notify_task_completed(cls, task_name: str) -> bool:
        """Notify that a background task completed."""
        return cls.notify(
            title="Task Completed",
            message=task_name,
        )


class ScheduledTaskResult:
    """Result of a scheduled task execution."""
    
    def __init__(
        self,
        task_name: str,
        success: bool,
        message: str = "",
        data: Optional[dict] = None,
    ):
        self.task_name = task_name
        self.success = success
        self.message = message
        self.data = data or {}
        self.timestamp = datetime.now()


class EmailCheckTask:
    """
    Scheduled task to check for new emails and process them.
    """
    
    def __init__(
        self,
        settings: AppSettings,
        on_new_email: Optional[Callable] = None,
        on_meeting_request: Optional[Callable] = None,
    ):
        self.settings = settings
        self.on_new_email = on_new_email
        self.on_meeting_request = on_meeting_request
        self._last_check_time: Optional[datetime] = None
        self._processed_uids: set[str] = set()
        self._load_state()
    
    def _get_state_path(self) -> Path:
        return APP_DATA_DIR / "data" / "email_check_state.json"
    
    def _load_state(self) -> None:
        """Load the last check state."""
        state_path = self._get_state_path()
        if state_path.exists():
            try:
                with open(state_path, "r") as f:
                    data = json.load(f)
                    self._last_check_time = datetime.fromisoformat(data.get("last_check", ""))
                    self._processed_uids = set(data.get("processed_uids", []))
            except Exception as e:
                logger.warning(f"Failed to load email check state: {e}")
    
    def _save_state(self) -> None:
        """Save the check state."""
        state_path = self._get_state_path()
        state_path.parent.mkdir(parents=True, exist_ok=True)
        
        # Keep only recent UIDs (last 1000)
        recent_uids = list(self._processed_uids)[-1000:]
        
        with open(state_path, "w") as f:
            json.dump({
                "last_check": self._last_check_time.isoformat() if self._last_check_time else None,
                "processed_uids": recent_uids,
            }, f)
    
    async def run(self) -> ScheduledTaskResult:
        """Execute the email check task."""
        from src.email.handler import EmailClient, EmailAnalyzer
        
        try:
            client = EmailClient(self.settings)
            
            if not client.is_configured:
                return ScheduledTaskResult(
                    task_name="email_check",
                    success=False,
                    message="Email not configured",
                )
            
            # Fetch unread emails
            emails = client.fetch_unread(limit=20)
            new_emails = [e for e in emails if e.uid not in self._processed_uids]
            
            if not new_emails:
                self._last_check_time = datetime.now()
                return ScheduledTaskResult(
                    task_name="email_check",
                    success=True,
                    message="No new emails",
                )
            
            # Analyze new emails
            analyzer = EmailAnalyzer()
            meeting_requests = []
            
            for email in new_emails:
                self._processed_uids.add(email.uid)
                
                # Notify about new email
                if self.on_new_email:
                    self.on_new_email(email)
                else:
                    NotificationService.notify_new_email(email.sender_name or email.sender, email.subject)
                
                # Check for meeting requests
                try:
                    is_meeting, intent = await analyzer.is_meeting_request(email)
                    if is_meeting:
                        meeting_requests.append({
                            "email": email,
                            "intent": intent,
                        })
                        
                        if self.on_meeting_request:
                            self.on_meeting_request(email, intent)
                        else:
                            NotificationService.notify_meeting_request(
                                email.sender_name or email.sender,
                                intent.extracted_dates[0] if intent.extracted_dates else "Time TBD",
                            )
                except Exception as e:
                    logger.warning(f"Failed to analyze email {email.uid}: {e}")
            
            self._last_check_time = datetime.now()
            self._save_state()
            
            return ScheduledTaskResult(
                task_name="email_check",
                success=True,
                message=f"Processed {len(new_emails)} new email(s), {len(meeting_requests)} meeting request(s)",
                data={
                    "new_emails": len(new_emails),
                    "meeting_requests": len(meeting_requests),
                },
            )
            
        except Exception as e:
            logger.error(f"Email check task failed: {e}")
            return ScheduledTaskResult(
                task_name="email_check",
                success=False,
                message=str(e),
            )


class BackgroundWorker:
    """
    Background worker that manages scheduled tasks.
    Uses APScheduler for task scheduling.
    """
    
    def __init__(
        self,
        settings: Optional[AppSettings] = None,
        use_async: bool = True,
    ):
        self.settings = settings or AppSettings.load()
        self._use_async = use_async
        self._scheduler: Optional[AsyncIOScheduler | BackgroundScheduler] = None
        self._tasks: dict[str, Any] = {}
        self._event_listeners: list[Callable] = []
        self._running = False
    
    @property
    def is_running(self) -> bool:
        return self._running and self._scheduler is not None
    
    def _create_scheduler(self) -> AsyncIOScheduler | BackgroundScheduler:
        """Create the appropriate scheduler."""
        if self._use_async:
            return AsyncIOScheduler()
        return BackgroundScheduler()
    
    def add_event_listener(self, callback: Callable[[ScheduledTaskResult], None]) -> None:
        """Add a listener for task events."""
        self._event_listeners.append(callback)
    
    def _notify_listeners(self, result: ScheduledTaskResult) -> None:
        """Notify all event listeners."""
        for listener in self._event_listeners:
            try:
                listener(result)
            except Exception as e:
                logger.error(f"Event listener error: {e}")
    
    def start(self) -> None:
        """Start the background worker."""
        if self._running:
            logger.warning("Background worker already running")
            return
        
        self._scheduler = self._create_scheduler()
        
        # Add job event listeners
        def job_listener(event):
            if hasattr(event, "retval") and isinstance(event.retval, ScheduledTaskResult):
                self._notify_listeners(event.retval)
        
        self._scheduler.add_listener(job_listener, EVENT_JOB_EXECUTED | EVENT_JOB_ERROR)
        
        # Schedule default tasks
        self._schedule_default_tasks()
        
        self._scheduler.start()
        self._running = True
        logger.info("Background worker started")
    
    def stop(self) -> None:
        """Stop the background worker."""
        if self._scheduler:
            self._scheduler.shutdown(wait=False)
            self._scheduler = None
        self._running = False
        logger.info("Background worker stopped")
    
    def _schedule_default_tasks(self) -> None:
        """Schedule the default set of tasks."""
        if not self.settings.scheduler.enabled:
            logger.info("Scheduler disabled in settings")
            return
        
        # Email check task
        if self.settings.email.email_address:
            email_task = EmailCheckTask(self.settings)
            
            self._scheduler.add_job(
                email_task.run,
                trigger=IntervalTrigger(minutes=self.settings.scheduler.email_check_interval_minutes),
                id="email_check",
                name="Check for new emails",
                replace_existing=True,
            )
            self._tasks["email_check"] = email_task
            logger.info(f"Scheduled email check every {self.settings.scheduler.email_check_interval_minutes} minutes")
    
    def add_task(
        self,
        task_id: str,
        func: Callable,
        trigger: str = "interval",
        **trigger_kwargs,
    ) -> None:
        """
        Add a custom scheduled task.
        
        Args:
            task_id: Unique task identifier.
            func: Function to execute.
            trigger: Trigger type ('interval', 'cron', 'date').
            **trigger_kwargs: Trigger-specific arguments.
        """
        if not self._scheduler:
            raise RuntimeError("Scheduler not started")
        
        if trigger == "interval":
            trigger_obj = IntervalTrigger(**trigger_kwargs)
        elif trigger == "cron":
            trigger_obj = CronTrigger(**trigger_kwargs)
        else:
            raise ValueError(f"Unknown trigger type: {trigger}")
        
        self._scheduler.add_job(
            func,
            trigger=trigger_obj,
            id=task_id,
            name=task_id,
            replace_existing=True,
        )
        self._tasks[task_id] = func
    
    def remove_task(self, task_id: str) -> None:
        """Remove a scheduled task."""
        if self._scheduler:
            try:
                self._scheduler.remove_job(task_id)
                self._tasks.pop(task_id, None)
            except Exception as e:
                logger.warning(f"Failed to remove task {task_id}: {e}")
    
    def run_task_now(self, task_id: str) -> None:
        """Run a task immediately (in addition to its schedule)."""
        if self._scheduler and task_id in self._tasks:
            job = self._scheduler.get_job(task_id)
            if job:
                job.modify(next_run_time=datetime.now())
    
    def get_task_status(self) -> list[dict]:
        """Get status of all scheduled tasks."""
        if not self._scheduler:
            return []
        
        status = []
        for job in self._scheduler.get_jobs():
            status.append({
                "id": job.id,
                "name": job.name,
                "next_run": job.next_run_time.isoformat() if job.next_run_time else None,
                "trigger": str(job.trigger),
            })
        return status


class CalendarManager:
    """
    Simple calendar/schedule manager for tracking availability.
    Stores events in a local JSON file (can be extended to support .ics).
    """
    
    def __init__(self, settings: Optional[AppSettings] = None):
        self.settings = settings or AppSettings.load()
        self._events_file = APP_DATA_DIR / "data" / "calendar.json"
        self._events: list[dict] = self._load_events()
    
    def _load_events(self) -> list[dict]:
        """Load events from disk."""
        if self._events_file.exists():
            try:
                with open(self._events_file, "r") as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to load calendar: {e}")
        return []
    
    def _save_events(self) -> None:
        """Save events to disk."""
        self._events_file.parent.mkdir(parents=True, exist_ok=True)
        with open(self._events_file, "w") as f:
            json.dump(self._events, f, indent=2)
    
    def add_event(
        self,
        title: str,
        start_time: datetime,
        end_time: datetime,
        description: str = "",
        attendees: Optional[list[str]] = None,
    ) -> dict:
        """Add a calendar event."""
        event = {
            "id": f"event_{len(self._events)}_{int(start_time.timestamp())}",
            "title": title,
            "start": start_time.isoformat(),
            "end": end_time.isoformat(),
            "description": description,
            "attendees": attendees or [],
            "created": datetime.now().isoformat(),
        }
        self._events.append(event)
        self._save_events()
        return event
    
    def get_events(
        self,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> list[dict]:
        """Get events within a date range."""
        if start_date is None:
            start_date = datetime.now()
        if end_date is None:
            end_date = start_date + timedelta(days=30)
        
        filtered = []
        for event in self._events:
            event_start = datetime.fromisoformat(event["start"])
            if start_date <= event_start <= end_date:
                filtered.append(event)
        
        return sorted(filtered, key=lambda e: e["start"])
    
    def get_available_slots(
        self,
        date: datetime,
        duration_minutes: int = 60,
        working_hours: tuple[int, int] = (9, 17),
    ) -> list[tuple[datetime, datetime]]:
        """
        Find available time slots on a given date.
        
        Args:
            date: Date to check.
            duration_minutes: Required slot duration.
            working_hours: Tuple of (start_hour, end_hour) in 24h format.
        
        Returns:
            List of (start, end) datetime tuples for available slots.
        """
        start_hour, end_hour = working_hours
        day_start = date.replace(hour=start_hour, minute=0, second=0, microsecond=0)
        day_end = date.replace(hour=end_hour, minute=0, second=0, microsecond=0)
        
        # Get events for the day
        day_events = self.get_events(day_start, day_end)
        
        # Find busy periods
        busy_periods = []
        for event in day_events:
            event_start = datetime.fromisoformat(event["start"])
            event_end = datetime.fromisoformat(event["end"])
            busy_periods.append((event_start, event_end))
        
        # Sort by start time
        busy_periods.sort(key=lambda x: x[0])
        
        # Find available slots
        available = []
        current_time = day_start
        
        for busy_start, busy_end in busy_periods:
            if current_time + timedelta(minutes=duration_minutes) <= busy_start:
                available.append((current_time, busy_start))
            current_time = max(current_time, busy_end)
        
        # Check remaining time
        if current_time + timedelta(minutes=duration_minutes) <= day_end:
            available.append((current_time, day_end))
        
        return available
    
    def format_available_times(
        self,
        slots: list[tuple[datetime, datetime]],
        max_slots: int = 3,
    ) -> str:
        """Format available slots as a readable string."""
        if not slots:
            return "No available times found."
        
        lines = ["Available times:"]
        for i, (start, end) in enumerate(slots[:max_slots]):
            lines.append(f"- {start.strftime('%A, %B %d at %I:%M %p')} - {end.strftime('%I:%M %p')}")
        
        return "\n".join(lines)
