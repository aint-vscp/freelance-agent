"""
Onboarding Wizard - First-Run Experience.
Handles environment setup, template ingestion, and credential configuration.
"""

import asyncio
import webbrowser
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Optional, Callable, Any
import logging

from src.config import AppSettings, SecureCredentialStore, ensure_directories
from src.core.brain import OllamaManager

logger = logging.getLogger(__name__)


class OnboardingStep(Enum):
    """Steps in the onboarding wizard."""
    WELCOME = auto()
    SYSTEM_CHECK = auto()
    OLLAMA_SETUP = auto()
    MODEL_SELECTION = auto()
    MODEL_DOWNLOAD = auto()
    TEMPLATE_INGESTION = auto()
    EMAIL_SETUP = auto()
    FALLBACK_API = auto()
    COMPLETION = auto()


@dataclass
class StepResult:
    """Result of an onboarding step."""
    success: bool
    message: str
    data: Optional[dict] = None
    can_skip: bool = False
    requires_user_action: bool = False


class OnboardingState:
    """Tracks the state of the onboarding process."""
    
    def __init__(self):
        self.current_step = OnboardingStep.WELCOME
        self.completed_steps: set[OnboardingStep] = set()
        self.skipped_steps: set[OnboardingStep] = set()
        self.step_data: dict[OnboardingStep, dict] = {}
        self.settings = AppSettings.load()
    
    def complete_step(self, step: OnboardingStep, data: Optional[dict] = None) -> None:
        """Mark a step as completed."""
        self.completed_steps.add(step)
        if data:
            self.step_data[step] = data
    
    def skip_step(self, step: OnboardingStep) -> None:
        """Mark a step as skipped."""
        self.skipped_steps.add(step)
    
    def get_next_step(self) -> Optional[OnboardingStep]:
        """Get the next step in the sequence."""
        step_order = list(OnboardingStep)
        current_index = step_order.index(self.current_step)
        
        for i in range(current_index + 1, len(step_order)):
            next_step = step_order[i]
            if next_step not in self.completed_steps and next_step not in self.skipped_steps:
                return next_step
        
        return None
    
    def advance(self) -> bool:
        """Advance to the next step. Returns False if wizard is complete."""
        next_step = self.get_next_step()
        if next_step:
            self.current_step = next_step
            return True
        return False


class OnboardingWizard:
    """
    First-Run Onboarding Wizard.
    
    Guides users through:
    1. Environment check (system resources)
    2. Ollama installation and setup
    3. Model selection and download
    4. Template file ingestion
    5. Email credential configuration
    6. Optional fallback API setup
    """
    
    OLLAMA_DOWNLOAD_URL = "https://ollama.com/download"
    
    def __init__(
        self,
        progress_callback: Optional[Callable[[str, float], None]] = None,
        log_callback: Optional[Callable[[str], None]] = None,
    ):
        """
        Initialize the onboarding wizard.
        
        Args:
            progress_callback: Callback(message, progress_0_to_1) for progress updates.
            log_callback: Callback(message) for log messages.
        """
        self.state = OnboardingState()
        self.settings = self.state.settings
        self._progress_callback = progress_callback
        self._log_callback = log_callback
    
    def _log(self, message: str) -> None:
        """Log a message."""
        logger.info(message)
        if self._log_callback:
            self._log_callback(message)
    
    def _progress(self, message: str, progress: float) -> None:
        """Report progress."""
        if self._progress_callback:
            self._progress_callback(message, progress)
    
    # =========================================================================
    # STEP 1: Welcome & System Check
    # =========================================================================
    
    async def step_welcome(self) -> StepResult:
        """Welcome step - display welcome message and check if first run."""
        self._log("Welcome to Freelance Auto-Agent!")
        
        if self.settings.first_run_completed:
            return StepResult(
                success=True,
                message="Onboarding already completed. Starting main application.",
                can_skip=True,
            )
        
        return StepResult(
            success=True,
            message="Let's set up your automation agent. This wizard will guide you through the initial configuration.",
            requires_user_action=True,
        )
    
    async def step_system_check(self) -> StepResult:
        """Check system resources and requirements."""
        self._log("Checking system requirements...")
        self._progress("Analyzing system...", 0.1)
        
        system_info = OllamaManager.get_system_info()
        
        self._progress("System check complete", 1.0)
        
        # Determine if system can run local LLM
        can_run_local = system_info["total_ram_gb"] >= 8
        
        message_parts = [
            f"System RAM: {system_info['total_ram_gb']} GB",
            f"CPU Cores: {system_info['cpu_count']}",
            f"Recommended Model: {system_info['recommended_model']}",
        ]
        
        if not can_run_local:
            message_parts.append(
                "Warning: Your system has less than 8GB RAM. "
                "Local LLM may be slow. Consider using a cloud API fallback."
            )
        
        self.state.complete_step(OnboardingStep.SYSTEM_CHECK, system_info)
        
        return StepResult(
            success=True,
            message="\n".join(message_parts),
            data=system_info,
        )
    
    # =========================================================================
    # STEP 2: Ollama Setup
    # =========================================================================
    
    async def step_ollama_check(self) -> StepResult:
        """Check if Ollama is installed and running."""
        self._log("Checking Ollama installation...")
        self._progress("Looking for Ollama...", 0.3)
        
        # Check both command-line and app installation
        is_installed = OllamaManager.is_installed() or OllamaManager.is_ollama_app_installed()
        
        if not is_installed:
            return StepResult(
                success=False,
                message=(
                    "Ollama is not installed.\n\n"
                    "Ollama is a free, open-source local LLM runtime that powers this application.\n"
                    "Click 'Download Ollama' to open the download page, then install and return here.\n\n"
                    "After installing, make sure to run Ollama at least once (it should appear in your system tray)."
                ),
                data={"installed": False, "download_url": self.OLLAMA_DOWNLOAD_URL},
                requires_user_action=True,
                can_skip=True,  # Can skip if using cloud API fallback
            )
        
        # Check if Ollama is running
        is_running = await OllamaManager.check_ollama_running()
        
        if not is_running:
            self._log("Ollama installed but not running. Attempting to start...")
            self._progress("Starting Ollama server...", 0.5)
            OllamaManager.start_ollama()
            
            # Wait longer and retry multiple times
            max_retries = 10
            for i in range(max_retries):
                await asyncio.sleep(2)
                self._progress(f"Waiting for Ollama to start... ({i+1}/{max_retries})", 0.5 + (i * 0.04))
                is_running = await OllamaManager.check_ollama_running()
                if is_running:
                    break
        
        if is_running:
            self.settings.ollama.is_installed = True
            self.settings.save()
            self.state.complete_step(OnboardingStep.OLLAMA_SETUP, {"installed": True, "running": True})
            
            return StepResult(
                success=True,
                message="Ollama is installed and running!",
                data={"installed": True, "running": True},
            )
        
        return StepResult(
            success=False,
            message=(
                "Ollama is installed but could not be started automatically.\n\n"
                "Please try one of these:\n"
                "1. Look for 'Ollama' in your Start menu and run it\n"
                "2. Check your system tray for the Ollama icon (llama icon)\n"
                "3. Open a terminal and run: ollama serve\n\n"
                "Once Ollama is running, click 'Continue' to proceed."
            ),
            data={"installed": True, "running": False},
            requires_user_action=True,
        )
    
    def open_ollama_download(self) -> None:
        """Open Ollama download page in browser."""
        webbrowser.open(self.OLLAMA_DOWNLOAD_URL)
    
    # =========================================================================
    # STEP 3: Model Selection & Download
    # =========================================================================
    
    async def step_model_selection(self) -> StepResult:
        """Select and verify the LLM model."""
        self._log("Checking available models...")
        
        system_info = self.state.step_data.get(OnboardingStep.SYSTEM_CHECK, {})
        recommended_model = system_info.get("recommended_model", OllamaManager.get_recommended_model())
        
        # List currently installed models
        installed_models = await OllamaManager.list_models()
        installed_names = [m.get("name", "").split(":")[0] for m in installed_models]
        
        # Check if recommended model is already installed
        model_base = recommended_model.split(":")[0]
        if model_base in installed_names:
            self.settings.ollama.model = recommended_model
            self.settings.save()
            self.state.complete_step(OnboardingStep.MODEL_SELECTION, {"model": recommended_model})
            
            return StepResult(
                success=True,
                message=f"Model '{recommended_model}' is already installed and ready to use!",
                data={"model": recommended_model, "installed": True},
            )
        
        return StepResult(
            success=True,
            message=(
                f"Recommended model: {recommended_model}\n"
                f"Currently installed: {', '.join(installed_names) or 'None'}\n\n"
                "Click 'Download Model' to pull the recommended model."
            ),
            data={
                "recommended_model": recommended_model,
                "installed_models": installed_names,
            },
            requires_user_action=True,
        )
    
    async def step_model_download(
        self,
        model_name: Optional[str] = None,
        progress_callback: Optional[Callable[[str, int, int], None]] = None,
    ) -> StepResult:
        """Download the selected LLM model."""
        if model_name is None:
            system_info = self.state.step_data.get(OnboardingStep.SYSTEM_CHECK, {})
            model_name = system_info.get("recommended_model", OllamaManager.get_recommended_model())
        
        self._log(f"Downloading model: {model_name}")
        self._progress(f"Pulling {model_name}...", 0.0)
        
        def internal_progress(status: str, completed: int, total: int):
            if total > 0:
                pct = completed / total
                self._progress(f"{status}: {pct:.0%}", pct)
            else:
                self._progress(status, 0.5)
            
            if progress_callback:
                progress_callback(status, completed, total)
        
        success = await OllamaManager.pull_model(model_name, internal_progress)
        
        if success:
            self.settings.ollama.model = model_name
            self.settings.save()
            self.state.complete_step(OnboardingStep.MODEL_DOWNLOAD, {"model": model_name})
            
            return StepResult(
                success=True,
                message=f"Model '{model_name}' downloaded successfully!",
                data={"model": model_name},
            )
        
        return StepResult(
            success=False,
            message=f"Failed to download model '{model_name}'. Please check your internet connection and try again.",
        )
    
    # =========================================================================
    # STEP 4: Template Ingestion
    # =========================================================================
    
    async def step_template_ingestion(self, template_paths: Optional[list[str]] = None) -> StepResult:
        """Guide user to import document templates."""
        from src.core.template_parser import TemplateManager
        
        manager = TemplateManager(self.settings)
        
        if template_paths is None:
            # No templates provided yet - show instructions
            existing_templates = manager.list_templates()
            
            return StepResult(
                success=True,
                message=(
                    "Import Your Document Templates\n\n"
                    "Drag and drop your existing document templates (.docx files) such as:\n"
                    "- Contract templates\n"
                    "- Invoice templates\n"
                    "- Proposal templates\n"
                    "- Any other business documents\n\n"
                    f"Currently imported: {len(existing_templates)} template(s)\n\n"
                    "The app will analyze these templates to understand their structure "
                    "and fill them automatically with AI-generated content."
                ),
                data={"existing_templates": existing_templates},
                requires_user_action=True,
                can_skip=True,
            )
        
        # Process provided templates
        imported_count = 0
        results = []
        
        for path in template_paths:
            try:
                self._log(f"Analyzing template: {path}")
                metadata = manager.import_template(path)
                placeholder_names = [ph.name for ph in metadata.placeholders]
                
                results.append({
                    "name": metadata.name,
                    "type": metadata.template_type,
                    "placeholders": placeholder_names,
                    "success": True,
                })
                imported_count += 1
                
            except Exception as e:
                logger.error(f"Failed to import template {path}: {e}")
                results.append({
                    "path": path,
                    "error": str(e),
                    "success": False,
                })
        
        self.state.complete_step(OnboardingStep.TEMPLATE_INGESTION, {"imported": results})
        
        success_msg = f"Successfully imported {imported_count} template(s).\n\n"
        for r in results:
            if r.get("success"):
                success_msg += f"- {r['name']} ({r['type']}): {len(r['placeholders'])} placeholders\n"
            else:
                success_msg += f"- Failed: {r.get('path', 'Unknown')}: {r.get('error')}\n"
        
        return StepResult(
            success=imported_count > 0,
            message=success_msg,
            data={"results": results},
        )
    
    # =========================================================================
    # STEP 5: Email Setup
    # =========================================================================
    
    async def step_email_setup(
        self,
        email_address: Optional[str] = None,
        password: Optional[str] = None,
        imap_server: Optional[str] = None,
        smtp_server: Optional[str] = None,
    ) -> StepResult:
        """Configure email credentials."""
        
        if email_address is None:
            # Show setup instructions
            return StepResult(
                success=True,
                message=(
                    "Email Configuration\n\n"
                    "To enable automatic email monitoring and response drafting, "
                    "please configure your email account.\n\n"
                    "You will need:\n"
                    "- Your email address\n"
                    "- An App Password (not your regular password)\n"
                    "- IMAP server address (for reading emails)\n"
                    "- SMTP server address (for sending emails)\n\n"
                    "Common settings:\n"
                    "- Gmail: imap.gmail.com / smtp.gmail.com\n"
                    "- Outlook: outlook.office365.com / smtp.office365.com\n"
                    "- Yahoo: imap.mail.yahoo.com / smtp.mail.yahoo.com\n\n"
                    "Note: Your password is stored securely in Windows Credential Manager."
                ),
                requires_user_action=True,
                can_skip=True,
            )
        
        # Validate and save email settings
        try:
            # Store password securely
            if password:
                SecureCredentialStore.store_email_password(password)
            
            # Update settings
            self.settings.email.email_address = email_address
            if imap_server:
                self.settings.email.imap_server = imap_server
            if smtp_server:
                self.settings.email.smtp_server = smtp_server
            
            # Auto-detect servers if not provided
            if not self.settings.email.imap_server:
                domain = email_address.split("@")[-1].lower()
                if "gmail" in domain:
                    self.settings.email.imap_server = "imap.gmail.com"
                    self.settings.email.smtp_server = "smtp.gmail.com"
                elif "outlook" in domain or "hotmail" in domain:
                    self.settings.email.imap_server = "outlook.office365.com"
                    self.settings.email.smtp_server = "smtp.office365.com"
                elif "yahoo" in domain:
                    self.settings.email.imap_server = "imap.mail.yahoo.com"
                    self.settings.email.smtp_server = "smtp.mail.yahoo.com"
            
            self.settings.save()
            self.state.complete_step(OnboardingStep.EMAIL_SETUP, {"email": email_address})
            
            return StepResult(
                success=True,
                message=f"Email configured successfully for {email_address}",
                data={"email": email_address},
            )
            
        except Exception as e:
            logger.error(f"Email setup failed: {e}")
            return StepResult(
                success=False,
                message=f"Failed to configure email: {str(e)}",
            )
    
    # =========================================================================
    # STEP 6: Fallback API Setup (Optional)
    # =========================================================================
    
    async def step_fallback_api(
        self,
        provider: Optional[str] = None,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
    ) -> StepResult:
        """Configure fallback cloud API (optional)."""
        
        if provider is None:
            return StepResult(
                success=True,
                message=(
                    "Fallback API Configuration (Optional)\n\n"
                    "If your local LLM is unavailable or too slow, you can configure "
                    "a cloud API as a fallback.\n\n"
                    "Supported providers:\n"
                    "- OpenAI (GPT-4, GPT-3.5)\n"
                    "- Google Gemini\n\n"
                    "This is optional - the app works fully with just Ollama."
                ),
                requires_user_action=True,
                can_skip=True,
            )
        
        if provider == "none" or provider == "skip":
            self.settings.fallback_api.provider = "none"
            self.settings.save()
            self.state.skip_step(OnboardingStep.FALLBACK_API)
            
            return StepResult(
                success=True,
                message="Fallback API skipped. Using local Ollama only.",
                can_skip=True,
            )
        
        # Store API key securely
        if api_key:
            SecureCredentialStore.store_api_key(provider, api_key)
        
        self.settings.fallback_api.provider = provider
        self.settings.fallback_api.model = model or ("gpt-4o-mini" if provider == "openai" else "gemini-pro")
        self.settings.save()
        
        self.state.complete_step(OnboardingStep.FALLBACK_API, {"provider": provider})
        
        return StepResult(
            success=True,
            message=f"Fallback API configured: {provider}",
            data={"provider": provider},
        )
    
    # =========================================================================
    # STEP 7: Completion
    # =========================================================================
    
    async def step_completion(self) -> StepResult:
        """Complete the onboarding process."""
        ensure_directories()
        
        self.settings.first_run_completed = True
        self.settings.save()
        
        # Summary of configuration
        summary_parts = ["Setup Complete!\n"]
        
        if self.settings.ollama.is_installed:
            summary_parts.append(f"- Local LLM: {self.settings.ollama.model}")
        
        if self.settings.fallback_api.provider != "none":
            summary_parts.append(f"- Fallback API: {self.settings.fallback_api.provider}")
        
        if self.settings.email.email_address:
            summary_parts.append(f"- Email: {self.settings.email.email_address}")
        
        from src.core.template_parser import TemplateManager
        templates = TemplateManager(self.settings).list_templates()
        summary_parts.append(f"- Templates: {len(templates)} imported")
        
        summary_parts.append("\nYou're all set! Click 'Finish' to start using Freelance Auto-Agent.")
        
        self.state.complete_step(OnboardingStep.COMPLETION)
        
        return StepResult(
            success=True,
            message="\n".join(summary_parts),
        )
    
    # =========================================================================
    # Main Flow Control
    # =========================================================================
    
    async def run_step(self, step: OnboardingStep, **kwargs) -> StepResult:
        """Run a specific onboarding step."""
        step_handlers = {
            OnboardingStep.WELCOME: self.step_welcome,
            OnboardingStep.SYSTEM_CHECK: self.step_system_check,
            OnboardingStep.OLLAMA_SETUP: self.step_ollama_check,
            OnboardingStep.MODEL_SELECTION: self.step_model_selection,
            OnboardingStep.MODEL_DOWNLOAD: lambda: self.step_model_download(**kwargs),
            OnboardingStep.TEMPLATE_INGESTION: lambda: self.step_template_ingestion(kwargs.get("template_paths")),
            OnboardingStep.EMAIL_SETUP: lambda: self.step_email_setup(**kwargs),
            OnboardingStep.FALLBACK_API: lambda: self.step_fallback_api(**kwargs),
            OnboardingStep.COMPLETION: self.step_completion,
        }
        
        handler = step_handlers.get(step)
        if handler:
            return await handler()
        
        return StepResult(success=False, message=f"Unknown step: {step}")
    
    def is_complete(self) -> bool:
        """Check if onboarding is complete."""
        return OnboardingStep.COMPLETION in self.state.completed_steps
