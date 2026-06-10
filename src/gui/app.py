"""
Main GUI Application using CustomTkinter.
Modern, dark-mode friendly desktop interface.
"""

import asyncio
import threading
import queue
from pathlib import Path
from typing import Optional, Callable
import logging

import customtkinter as ctk
from PIL import Image

from src.config import AppSettings, APP_DATA_DIR
from src.onboarding import OnboardingWizard, OnboardingStep, StepResult

logger = logging.getLogger(__name__)

# Configure CustomTkinter appearance
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")


class AsyncHelper:
    """Helper class to run async functions from Tkinter callbacks."""
    
    def __init__(self, root: ctk.CTk):
        self.root = root
        self._queue: queue.Queue = queue.Queue()
        self._check_queue()
    
    def _check_queue(self):
        """Process queued callbacks."""
        try:
            while True:
                callback, args = self._queue.get_nowait()
                callback(*args)
        except queue.Empty:
            pass
        self.root.after(100, self._check_queue)
    
    def run_async(self, coro, callback: Optional[Callable] = None):
        """Run an async coroutine and optionally call callback with result."""
        def run_in_thread():
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                result = loop.run_until_complete(coro)
                if callback:
                    self._queue.put((callback, (result,)))
            except Exception as e:
                logger.error(f"Async task error: {e}")
                if callback:
                    self._queue.put((callback, (None,)))
            finally:
                loop.close()
        
        thread = threading.Thread(target=run_in_thread, daemon=True)
        thread.start()


class OnboardingFrame(ctk.CTkFrame):
    """
    First-Run Onboarding Wizard UI.
    Guides users through initial setup.
    """
    
    def __init__(self, parent, on_complete: Callable, async_helper: AsyncHelper):
        super().__init__(parent)
        self.on_complete = on_complete
        self.async_helper = async_helper
        self.wizard = OnboardingWizard(
            progress_callback=self._on_progress,
            log_callback=self._on_log,
        )
        
        self._setup_ui()
        self._current_step = OnboardingStep.WELCOME
        self._show_step(OnboardingStep.WELCOME)
    
    def _setup_ui(self):
        """Set up the onboarding UI components."""
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        
        # Header
        self.header_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.header_frame.grid(row=0, column=0, padx=40, pady=(40, 20), sticky="ew")
        
        self.title_label = ctk.CTkLabel(
            self.header_frame,
            text="Freelance Auto-Agent",
            font=ctk.CTkFont(size=28, weight="bold"),
        )
        self.title_label.pack(anchor="w")
        
        self.subtitle_label = ctk.CTkLabel(
            self.header_frame,
            text="Initial Setup",
            font=ctk.CTkFont(size=16),
            text_color="gray",
        )
        self.subtitle_label.pack(anchor="w")
        
        # Main content area
        self.content_frame = ctk.CTkFrame(self)
        self.content_frame.grid(row=1, column=0, padx=40, pady=10, sticky="nsew")
        self.content_frame.grid_columnconfigure(0, weight=1)
        self.content_frame.grid_rowconfigure(1, weight=1)
        
        # Step title
        self.step_title = ctk.CTkLabel(
            self.content_frame,
            text="Welcome",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        self.step_title.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="w")
        
        # Step content (text area)
        self.step_content = ctk.CTkTextbox(
            self.content_frame,
            wrap="word",
            font=ctk.CTkFont(size=14),
            height=200,
        )
        self.step_content.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        
        # Progress bar
        self.progress_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        self.progress_frame.grid(row=2, column=0, padx=20, pady=10, sticky="ew")
        
        self.progress_label = ctk.CTkLabel(
            self.progress_frame,
            text="",
            font=ctk.CTkFont(size=12),
        )
        self.progress_label.pack(anchor="w")
        
        self.progress_bar = ctk.CTkProgressBar(self.progress_frame)
        self.progress_bar.pack(fill="x", pady=(5, 0))
        self.progress_bar.set(0)
        
        # Input frame (dynamic based on step)
        self.input_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        self.input_frame.grid(row=3, column=0, padx=20, pady=10, sticky="ew")
        
        # Button frame
        self.button_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.button_frame.grid(row=2, column=0, padx=40, pady=(10, 40), sticky="ew")
        
        self.skip_button = ctk.CTkButton(
            self.button_frame,
            text="Skip",
            width=100,
            fg_color="transparent",
            border_width=1,
            command=self._on_skip,
        )
        self.skip_button.pack(side="left")
        
        self.next_button = ctk.CTkButton(
            self.button_frame,
            text="Continue",
            width=120,
            command=self._on_next,
        )
        self.next_button.pack(side="right")
        
        self.action_button = ctk.CTkButton(
            self.button_frame,
            text="Download",
            width=120,
            command=self._on_action,
        )
        self.action_button.pack(side="right", padx=(0, 10))
        self.action_button.pack_forget()  # Hidden by default
    
    def _show_step(self, step: OnboardingStep):
        """Display a specific onboarding step."""
        self._current_step = step
        self.wizard.state.current_step = step
        
        # Clear input frame
        for widget in self.input_frame.winfo_children():
            widget.destroy()
        
        # Run the step
        self.async_helper.run_async(
            self.wizard.run_step(step),
            self._on_step_result,
        )
    
    def _on_step_result(self, result: Optional[StepResult]):
        """Handle step result."""
        if result is None:
            self._show_message("Error", "An error occurred. Please try again.")
            # Re-enable buttons on error
            self.next_button.configure(state="normal")
            self.skip_button.configure(state="normal")
            return
        
        # Auto-advance for MODEL_DOWNLOAD step if successful
        if self._current_step == OnboardingStep.MODEL_DOWNLOAD and result.success:
            self.wizard.state.complete_step(self._current_step, result.data)
            # Show success briefly, then auto-advance
            self.step_content.configure(state="normal")
            self.step_content.delete("1.0", "end")
            self.step_content.insert("1.0", result.message)
            self.step_content.configure(state="disabled")
            self.progress_bar.set(1.0)
            self.progress_label.configure(text="Complete!")
            # Schedule advance to next step after 1.5 seconds
            self.after(1500, self._advance_after_download)
            return
        
        # Update UI
        step_titles = {
            OnboardingStep.WELCOME: "Welcome",
            OnboardingStep.SYSTEM_CHECK: "System Requirements",
            OnboardingStep.OLLAMA_SETUP: "Ollama Setup",
            OnboardingStep.MODEL_SELECTION: "Model Selection",
            OnboardingStep.MODEL_DOWNLOAD: "Downloading Model",
            OnboardingStep.TEMPLATE_INGESTION: "Import Templates",
            OnboardingStep.EMAIL_SETUP: "Email Configuration",
            OnboardingStep.FALLBACK_API: "Backup API (Optional)",
            OnboardingStep.COMPLETION: "Setup Complete",
        }
        
        self.step_title.configure(text=step_titles.get(self._current_step, "Setup"))
        
        # Update content
        self.step_content.configure(state="normal")
        self.step_content.delete("1.0", "end")
        self.step_content.insert("1.0", result.message)
        self.step_content.configure(state="disabled")
        
        # Re-enable buttons (they may have been disabled during async operations)
        self.next_button.configure(state="normal")
        self.action_button.configure(state="normal")
        
        # Update buttons
        self.skip_button.configure(state="normal" if result.can_skip else "disabled")
        
        if self._current_step == OnboardingStep.COMPLETION:
            self.next_button.configure(text="Finish")
            self.skip_button.pack_forget()
        elif result.requires_user_action:
            self.next_button.configure(text="Continue")
        else:
            self.next_button.configure(text="Next")
        
        # Show action button for specific steps
        self._configure_action_button(result)
        
        # Show input fields for specific steps
        self._configure_input_fields(result)
        
        # Reset progress bar
        self.progress_bar.set(0)
        self.progress_label.configure(text="")
    
    def _configure_action_button(self, result: StepResult):
        """Configure the action button based on current step."""
        self.action_button.pack_forget()
        
        if self._current_step == OnboardingStep.OLLAMA_SETUP and result.data and not result.data.get("installed"):
            self.action_button.configure(text="Download Ollama")
            self.action_button.pack(side="right", padx=(0, 10))
        
        elif self._current_step == OnboardingStep.MODEL_SELECTION and result.data and not result.data.get("installed"):
            self.action_button.configure(text="Download Model")
            self.action_button.pack(side="right", padx=(0, 10))
        
        elif self._current_step == OnboardingStep.TEMPLATE_INGESTION:
            self.action_button.configure(text="Browse Files")
            self.action_button.pack(side="right", padx=(0, 10))
    
    def _configure_input_fields(self, result: StepResult):
        """Configure input fields based on current step."""
        if self._current_step == OnboardingStep.EMAIL_SETUP and result.requires_user_action:
            # Email input fields
            ctk.CTkLabel(self.input_frame, text="Email Address:").grid(row=0, column=0, sticky="w", pady=5)
            self.email_entry = ctk.CTkEntry(self.input_frame, width=300)
            self.email_entry.grid(row=0, column=1, pady=5, padx=10)
            
            ctk.CTkLabel(self.input_frame, text="App Password:").grid(row=1, column=0, sticky="w", pady=5)
            self.password_entry = ctk.CTkEntry(self.input_frame, width=300, show="*")
            self.password_entry.grid(row=1, column=1, pady=5, padx=10)
            
            ctk.CTkLabel(self.input_frame, text="IMAP Server:").grid(row=2, column=0, sticky="w", pady=5)
            self.imap_entry = ctk.CTkEntry(self.input_frame, width=300, placeholder_text="Auto-detected")
            self.imap_entry.grid(row=2, column=1, pady=5, padx=10)
        
        elif self._current_step == OnboardingStep.FALLBACK_API and result.requires_user_action:
            # API provider selection
            ctk.CTkLabel(self.input_frame, text="Provider:").grid(row=0, column=0, sticky="w", pady=5)
            self.provider_var = ctk.StringVar(value="none")
            self.provider_menu = ctk.CTkOptionMenu(
                self.input_frame,
                values=["none", "openai"],
                variable=self.provider_var,
                width=200,
            )
            self.provider_menu.grid(row=0, column=1, pady=5, padx=10)
            
            ctk.CTkLabel(self.input_frame, text="API Key:").grid(row=1, column=0, sticky="w", pady=5)
            self.api_key_entry = ctk.CTkEntry(self.input_frame, width=300, show="*")
            self.api_key_entry.grid(row=1, column=1, pady=5, padx=10)
    
    def _on_progress(self, message: str, progress: float):
        """Handle progress updates."""
        self.progress_label.configure(text=message)
        self.progress_bar.set(progress)
    
    def _advance_after_download(self):
        """Auto-advance to next step after model download."""
        next_step = self.wizard.state.get_next_step()
        if next_step:
            self._show_step(next_step)
        else:
            self._show_step(OnboardingStep.COMPLETION)
    
    def _on_log(self, message: str):
        """Handle log messages."""
        self.step_content.configure(state="normal")
        self.step_content.insert("end", f"\n{message}")
        self.step_content.configure(state="disabled")
        self.step_content.see("end")
    
    def _on_next(self):
        """Handle next button click."""
        if self._current_step == OnboardingStep.COMPLETION:
            self.on_complete()
            return
        
        # Collect input data based on current step
        kwargs = {}
        
        if self._current_step == OnboardingStep.EMAIL_SETUP and hasattr(self, "email_entry"):
            email = self.email_entry.get().strip()
            password = self.password_entry.get()
            imap = self.imap_entry.get().strip()
            
            if email and password:
                kwargs = {
                    "email_address": email,
                    "password": password,
                    "imap_server": imap if imap else None,
                }
        
        elif self._current_step == OnboardingStep.FALLBACK_API and hasattr(self, "provider_var"):
            provider = self.provider_var.get()
            api_key = self.api_key_entry.get() if hasattr(self, "api_key_entry") else ""
            kwargs = {
                "provider": provider,
                "api_key": api_key if api_key else None,
            }
        
        # Complete current step and advance
        self.wizard.state.complete_step(self._current_step, kwargs)
        
        next_step = self.wizard.state.get_next_step()
        if next_step:
            self._show_step(next_step)
        else:
            self._show_step(OnboardingStep.COMPLETION)
    
    def _on_skip(self):
        """Handle skip button click."""
        self.wizard.state.skip_step(self._current_step)
        
        next_step = self.wizard.state.get_next_step()
        if next_step:
            self._show_step(next_step)
        else:
            self._show_step(OnboardingStep.COMPLETION)
    
    def _on_action(self):
        """Handle action button click."""
        if self._current_step == OnboardingStep.OLLAMA_SETUP:
            self.wizard.open_ollama_download()
            self._show_message("Info", "After installing Ollama, click 'Continue' to proceed.")
        
        elif self._current_step == OnboardingStep.MODEL_SELECTION:
            self.next_button.configure(state="disabled")
            self.action_button.configure(state="disabled")
            self._show_step(OnboardingStep.MODEL_DOWNLOAD)
        
        elif self._current_step == OnboardingStep.TEMPLATE_INGESTION:
            self._browse_templates()
    
    def _browse_templates(self):
        """Open file browser for template selection."""
        from tkinter import filedialog
        
        files = filedialog.askopenfilenames(
            title="Select Document Templates",
            filetypes=[
                ("Word Documents", "*.docx"),
                ("All Files", "*.*"),
            ],
        )
        
        if files:
            self.async_helper.run_async(
                self.wizard.step_template_ingestion(list(files)),
                self._on_step_result,
            )
    
    def _show_message(self, title: str, message: str):
        """Show a message in the content area."""
        self.step_content.configure(state="normal")
        self.step_content.insert("end", f"\n\n{title}: {message}")
        self.step_content.configure(state="disabled")
        self.step_content.see("end")


class MainAppFrame(ctk.CTkFrame):
    """
    Main application interface after onboarding.
    """
    
    def __init__(self, parent, async_helper: AsyncHelper, settings: AppSettings):
        super().__init__(parent)
        self.async_helper = async_helper
        self.settings = settings
        self._brain = None
        self._worker = None
        
        self._setup_ui()
        self._initialize_services()
    
    def _setup_ui(self):
        """Set up the main application UI."""
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        
        # Sidebar
        self.sidebar = ctk.CTkFrame(self, width=200, corner_radius=0)
        self.sidebar.grid(row=0, column=0, sticky="nsew")
        self.sidebar.grid_rowconfigure(10, weight=1)
        
        # Logo/Title
        self.logo_label = ctk.CTkLabel(
            self.sidebar,
            text="Freelance\nAuto-Agent",
            font=ctk.CTkFont(size=20, weight="bold"),
        )
        self.logo_label.grid(row=0, column=0, padx=20, pady=(20, 30))
        
        # Navigation buttons
        self.nav_buttons = {}
        nav_items = [
            ("dashboard", "Dashboard"),
            ("documents", "Documents"),
            ("emails", "Emails"),
            ("schedule", "Schedule"),
            ("templates", "Templates"),
            ("settings", "Settings"),
        ]
        
        for i, (key, label) in enumerate(nav_items):
            btn = ctk.CTkButton(
                self.sidebar,
                text=label,
                fg_color="transparent",
                text_color=("gray10", "gray90"),
                hover_color=("gray70", "gray30"),
                anchor="w",
                command=lambda k=key: self._show_page(k),
            )
            btn.grid(row=i + 1, column=0, padx=10, pady=5, sticky="ew")
            self.nav_buttons[key] = btn
        
        # Status indicator
        self.status_frame = ctk.CTkFrame(self.sidebar, fg_color="transparent")
        self.status_frame.grid(row=11, column=0, padx=10, pady=10, sticky="ew")
        
        self.status_label = ctk.CTkLabel(
            self.status_frame,
            text="LLM: Connecting...",
            font=ctk.CTkFont(size=11),
            text_color="gray",
        )
        self.status_label.pack(anchor="w")
        
        # Main content area
        self.content_frame = ctk.CTkFrame(self)
        self.content_frame.grid(row=0, column=1, sticky="nsew", padx=10, pady=10)
        self.content_frame.grid_columnconfigure(0, weight=1)
        self.content_frame.grid_rowconfigure(1, weight=1)
        
        # Page title
        self.page_title = ctk.CTkLabel(
            self.content_frame,
            text="Dashboard",
            font=ctk.CTkFont(size=24, weight="bold"),
        )
        self.page_title.grid(row=0, column=0, padx=20, pady=(20, 10), sticky="w")
        
        # Page content
        self.page_frame = ctk.CTkFrame(self.content_frame, fg_color="transparent")
        self.page_frame.grid(row=1, column=0, padx=20, pady=10, sticky="nsew")
        
        # Initialize with dashboard
        self._show_page("dashboard")
    
    def _initialize_services(self):
        """Initialize background services."""
        from src.core.brain import LocalBrain
        from src.scheduler.worker import BackgroundWorker
        
        # Initialize brain
        self._brain = LocalBrain(self.settings)
        self.async_helper.run_async(self._brain.initialize(), self._on_brain_initialized)
        
        # Initialize background worker
        self._worker = BackgroundWorker(self.settings, use_async=False)
        self._worker.start()
    
    def _on_brain_initialized(self, success: bool):
        """Handle brain initialization result."""
        if success:
            provider = self._brain.current_provider
            self.status_label.configure(
                text=f"LLM: {provider.value if provider else 'Unknown'}",
                text_color="green",
            )
        else:
            self.status_label.configure(
                text="LLM: Not available",
                text_color="red",
            )
    
    def _show_page(self, page_key: str):
        """Switch to a different page."""
        # Update nav button states
        for key, btn in self.nav_buttons.items():
            if key == page_key:
                btn.configure(fg_color=("gray75", "gray25"))
            else:
                btn.configure(fg_color="transparent")
        
        # Clear page content
        for widget in self.page_frame.winfo_children():
            widget.destroy()
        
        # Update title
        titles = {
            "dashboard": "Dashboard",
            "documents": "Document Generation",
            "emails": "Email Management",
            "schedule": "Schedule",
            "templates": "Template Manager",
            "settings": "Settings",
        }
        self.page_title.configure(text=titles.get(page_key, ""))
        
        # Load page content
        if page_key == "dashboard":
            self._load_dashboard()
        elif page_key == "documents":
            self._load_documents_page()
        elif page_key == "emails":
            self._load_emails_page()
        elif page_key == "templates":
            self._load_templates_page()
        elif page_key == "settings":
            self._load_settings_page()
    
    def _load_dashboard(self):
        """Load the dashboard page."""
        # Quick actions
        actions_frame = ctk.CTkFrame(self.page_frame)
        actions_frame.pack(fill="x", pady=(0, 20))
        
        ctk.CTkLabel(
            actions_frame,
            text="Quick Actions",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 10))
        
        buttons_frame = ctk.CTkFrame(actions_frame, fg_color="transparent")
        buttons_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        ctk.CTkButton(
            buttons_frame,
            text="Generate Contract",
            command=lambda: self._show_page("documents"),
        ).pack(side="left", padx=(0, 10))
        
        ctk.CTkButton(
            buttons_frame,
            text="Check Emails",
            command=self._check_emails,
        ).pack(side="left", padx=(0, 10))
        
        ctk.CTkButton(
            buttons_frame,
            text="Import Template",
            command=lambda: self._show_page("templates"),
        ).pack(side="left")
        
        # Recent activity
        activity_frame = ctk.CTkFrame(self.page_frame)
        activity_frame.pack(fill="both", expand=True)
        
        ctk.CTkLabel(
            activity_frame,
            text="Recent Activity",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 10))
        
        self.activity_list = ctk.CTkTextbox(activity_frame, height=200)
        self.activity_list.pack(fill="both", expand=True, padx=15, pady=(0, 15))
        self.activity_list.insert("1.0", "No recent activity.\n\nStart by importing templates or checking emails.")
        self.activity_list.configure(state="disabled")
    
    def _load_documents_page(self):
        """Load the document generation page."""
        # Prompt input
        prompt_frame = ctk.CTkFrame(self.page_frame)
        prompt_frame.pack(fill="x", pady=(0, 20))
        
        ctk.CTkLabel(
            prompt_frame,
            text="What would you like to create?",
            font=ctk.CTkFont(size=14),
        ).pack(anchor="w", padx=15, pady=(15, 5))
        
        self.doc_prompt = ctk.CTkTextbox(prompt_frame, height=100)
        self.doc_prompt.pack(fill="x", padx=15, pady=(0, 10))
        self.doc_prompt.insert("1.0", "Example: Generate a contract for Client ABC for a web development project worth $5,000")
        
        # Template selection
        template_frame = ctk.CTkFrame(prompt_frame, fg_color="transparent")
        template_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        ctk.CTkLabel(template_frame, text="Template:").pack(side="left")
        
        from src.core.template_parser import TemplateManager
        templates = TemplateManager(self.settings).list_templates()
        template_names = [t["name"] for t in templates] if templates else ["No templates"]
        
        self.template_var = ctk.StringVar(value=template_names[0] if template_names else "")
        self.template_menu = ctk.CTkOptionMenu(
            template_frame,
            values=template_names,
            variable=self.template_var,
            width=200,
        )
        self.template_menu.pack(side="left", padx=10)
        
        ctk.CTkLabel(template_frame, text="Format:").pack(side="left", padx=(20, 0))
        self.format_var = ctk.StringVar(value="PDF")
        ctk.CTkOptionMenu(
            template_frame,
            values=["PDF", "DOCX"],
            variable=self.format_var,
            width=100,
        ).pack(side="left", padx=10)
        
        ctk.CTkButton(
            template_frame,
            text="Generate Document",
            command=self._generate_document,
        ).pack(side="right")
        
        # Output area
        output_frame = ctk.CTkFrame(self.page_frame)
        output_frame.pack(fill="both", expand=True)
        
        ctk.CTkLabel(
            output_frame,
            text="Generated Content",
            font=ctk.CTkFont(size=14, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 5))
        
        self.doc_output = ctk.CTkTextbox(output_frame)
        self.doc_output.pack(fill="both", expand=True, padx=15, pady=(0, 15))
    
    def _load_emails_page(self):
        """Load the emails page."""
        # Controls
        controls_frame = ctk.CTkFrame(self.page_frame, fg_color="transparent")
        controls_frame.pack(fill="x", pady=(0, 10))
        
        ctk.CTkButton(
            controls_frame,
            text="Check for New Emails",
            command=self._check_emails,
        ).pack(side="left")
        
        ctk.CTkButton(
            controls_frame,
            text="Refresh",
            fg_color="transparent",
            border_width=1,
            command=self._refresh_emails,
        ).pack(side="left", padx=10)
        
        # Email list
        self.email_list_frame = ctk.CTkScrollableFrame(self.page_frame)
        self.email_list_frame.pack(fill="both", expand=True)
        
        ctk.CTkLabel(
            self.email_list_frame,
            text="Configure email in Settings to view messages.",
            text_color="gray",
        ).pack(pady=50)
    
    def _load_templates_page(self):
        """Load the templates management page."""
        # Import button
        controls_frame = ctk.CTkFrame(self.page_frame, fg_color="transparent")
        controls_frame.pack(fill="x", pady=(0, 10))
        
        ctk.CTkButton(
            controls_frame,
            text="Import Template",
            command=self._import_template,
        ).pack(side="left")
        
        # Templates list
        templates_list = ctk.CTkScrollableFrame(self.page_frame)
        templates_list.pack(fill="both", expand=True)
        
        from src.core.template_parser import TemplateManager
        manager = TemplateManager(self.settings)
        templates = manager.list_templates()
        
        if not templates:
            ctk.CTkLabel(
                templates_list,
                text="No templates imported yet.\nClick 'Import Template' to add your document templates.",
                text_color="gray",
            ).pack(pady=50)
        else:
            for template in templates:
                frame = ctk.CTkFrame(templates_list)
                frame.pack(fill="x", pady=5, padx=5)
                
                ctk.CTkLabel(
                    frame,
                    text=template["name"],
                    font=ctk.CTkFont(weight="bold"),
                ).pack(anchor="w", padx=10, pady=(10, 0))
                
                ctk.CTkLabel(
                    frame,
                    text=f"Type: {template['template_type']} | Placeholders: {len(template.get('placeholders', []))}",
                    text_color="gray",
                ).pack(anchor="w", padx=10, pady=(0, 10))
    
    def _load_settings_page(self):
        """Load the settings page."""
        # LLM Settings
        llm_frame = ctk.CTkFrame(self.page_frame)
        llm_frame.pack(fill="x", pady=(0, 20))
        
        ctk.CTkLabel(
            llm_frame,
            text="LLM Settings",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 10))
        
        # Ollama model
        model_frame = ctk.CTkFrame(llm_frame, fg_color="transparent")
        model_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        ctk.CTkLabel(model_frame, text="Ollama Model:").pack(side="left")
        model_entry = ctk.CTkEntry(model_frame, width=200)
        model_entry.insert(0, self.settings.ollama.model)
        model_entry.pack(side="left", padx=10)
        
        # Email Settings
        email_frame = ctk.CTkFrame(self.page_frame)
        email_frame.pack(fill="x", pady=(0, 20))
        
        ctk.CTkLabel(
            email_frame,
            text="Email Settings",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 10))
        
        email_config_frame = ctk.CTkFrame(email_frame, fg_color="transparent")
        email_config_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        ctk.CTkLabel(email_config_frame, text="Email:").grid(row=0, column=0, sticky="w", pady=5)
        email_entry = ctk.CTkEntry(email_config_frame, width=250)
        email_entry.insert(0, self.settings.email.email_address)
        email_entry.grid(row=0, column=1, pady=5, padx=10)
        
        ctk.CTkLabel(email_config_frame, text="IMAP Server:").grid(row=1, column=0, sticky="w", pady=5)
        imap_entry = ctk.CTkEntry(email_config_frame, width=250)
        imap_entry.insert(0, self.settings.email.imap_server)
        imap_entry.grid(row=1, column=1, pady=5, padx=10)
        
        # Scheduler Settings
        scheduler_frame = ctk.CTkFrame(self.page_frame)
        scheduler_frame.pack(fill="x", pady=(0, 20))
        
        ctk.CTkLabel(
            scheduler_frame,
            text="Scheduler Settings",
            font=ctk.CTkFont(size=16, weight="bold"),
        ).pack(anchor="w", padx=15, pady=(15, 10))
        
        interval_frame = ctk.CTkFrame(scheduler_frame, fg_color="transparent")
        interval_frame.pack(fill="x", padx=15, pady=(0, 15))
        
        ctk.CTkLabel(interval_frame, text="Email check interval (minutes):").pack(side="left")
        interval_entry = ctk.CTkEntry(interval_frame, width=80)
        interval_entry.insert(0, str(self.settings.scheduler.email_check_interval_minutes))
        interval_entry.pack(side="left", padx=10)
        
        # Save button
        ctk.CTkButton(
            self.page_frame,
            text="Save Settings",
            command=self._save_settings,
        ).pack(pady=20)
    
    def _check_emails(self):
        """Manually trigger email check."""
        if self._worker:
            self._worker.run_task_now("email_check")
    
    def _refresh_emails(self):
        """Refresh the email list."""
        self._load_emails_page()
    
    def _import_template(self):
        """Import a new template."""
        from tkinter import filedialog
        
        file = filedialog.askopenfilename(
            title="Select Document Template",
            filetypes=[("Word Documents", "*.docx")],
        )
        
        if file:
            from src.core.template_parser import TemplateManager
            manager = TemplateManager(self.settings)
            try:
                metadata = manager.import_template(file)
                self._load_templates_page()
            except Exception as e:
                logger.error(f"Failed to import template: {e}")
    
    def _generate_document(self):
        """Generate a document from prompt."""
        prompt = self.doc_prompt.get("1.0", "end").strip()
        template_name = self.template_var.get()
        output_format = self.format_var.get().lower()
        
        if not prompt or template_name == "No templates":
            return
        
        self.doc_output.configure(state="normal")
        self.doc_output.delete("1.0", "end")
        self.doc_output.insert("1.0", "Generating content...")
        self.doc_output.configure(state="disabled")
        
        async def generate():
            if self._brain and self._brain.is_ready:
                response = await self._brain.think(
                    prompt=prompt,
                    task_type="document_generation",
                )
                return response.content
            return "Error: LLM not available"
        
        def on_result(content):
            self.doc_output.configure(state="normal")
            self.doc_output.delete("1.0", "end")
            self.doc_output.insert("1.0", content if content else "Generation failed.")
            self.doc_output.configure(state="disabled")
        
        self.async_helper.run_async(generate(), on_result)
    
    def _save_settings(self):
        """Save settings changes."""
        self.settings.save()
    
    def cleanup(self):
        """Clean up resources."""
        if self._worker:
            self._worker.stop()


class FreelanceAutoAgentApp(ctk.CTk):
    """
    Main application window.
    """
    
    def __init__(self):
        super().__init__()
        
        self.title("Freelance Auto-Agent")
        self.geometry("1200x800")
        self.minsize(900, 600)
        
        # Center window
        self.update_idletasks()
        width = self.winfo_width()
        height = self.winfo_height()
        x = (self.winfo_screenwidth() // 2) - (width // 2)
        y = (self.winfo_screenheight() // 2) - (height // 2)
        self.geometry(f"+{x}+{y}")
        
        self.settings = AppSettings.load()
        self.async_helper = AsyncHelper(self)
        
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)
        
        # Check if first run
        if not self.settings.first_run_completed:
            self._show_onboarding()
        else:
            self._show_main_app()
        
        # Handle close
        self.protocol("WM_DELETE_WINDOW", self._on_close)
    
    def _show_onboarding(self):
        """Show the onboarding wizard."""
        self.current_frame = OnboardingFrame(
            self,
            on_complete=self._on_onboarding_complete,
            async_helper=self.async_helper,
        )
        self.current_frame.grid(row=0, column=0, sticky="nsew")
    
    def _show_main_app(self):
        """Show the main application."""
        if hasattr(self, "current_frame"):
            self.current_frame.destroy()
        
        self.settings = AppSettings.load()
        self.current_frame = MainAppFrame(self, self.async_helper, self.settings)
        self.current_frame.grid(row=0, column=0, sticky="nsew")
    
    def _on_onboarding_complete(self):
        """Handle onboarding completion."""
        self._show_main_app()
    
    def _on_close(self):
        """Handle window close."""
        if hasattr(self, "current_frame") and hasattr(self.current_frame, "cleanup"):
            self.current_frame.cleanup()
        self.destroy()


def main():
    """Application entry point."""
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )
    
    # Ensure directories exist
    from src.config import ensure_directories
    ensure_directories()
    
    # Run app
    app = FreelanceAutoAgentApp()
    app.mainloop()


if __name__ == "__main__":
    main()
