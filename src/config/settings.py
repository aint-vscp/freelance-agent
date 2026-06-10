"""
Application Settings and Configuration Management.
Uses Pydantic for validation and secure storage for credentials.
"""

import json
import os
from pathlib import Path
from typing import Optional, Literal
from pydantic import BaseModel, Field, SecretStr
from pydantic_settings import BaseSettings
import keyring

APP_NAME = "FreelanceAutoAgent"
APP_DATA_DIR = Path(os.getenv("LOCALAPPDATA", "")) / APP_NAME

# Ensure app data directory exists
APP_DATA_DIR.mkdir(parents=True, exist_ok=True)


class OllamaSettings(BaseModel):
    """Ollama LLM configuration."""
    host: str = "http://localhost:11434"
    model: str = "llama3"
    timeout: int = 120
    is_installed: bool = False


class FallbackAPISettings(BaseModel):
    """Fallback cloud API configuration."""
    provider: Literal["openai", "gemini", "none"] = "none"
    model: str = ""
    # API key stored securely via keyring


class EmailSettings(BaseModel):
    """Email IMAP/SMTP configuration."""
    imap_server: str = ""
    imap_port: int = 993
    smtp_server: str = ""
    smtp_port: int = 587
    email_address: str = ""
    # Password stored securely via keyring


class SchedulerSettings(BaseModel):
    """Background scheduler configuration."""
    email_check_interval_minutes: int = 5
    enabled: bool = True


class DocumentSettings(BaseModel):
    """Document generation settings."""
    default_output_format: Literal["docx", "pdf"] = "pdf"
    templates_dir: str = str(APP_DATA_DIR / "templates")
    output_dir: str = str(APP_DATA_DIR / "generated")


class AppSettings(BaseSettings):
    """Main application settings."""
    first_run_completed: bool = False
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    fallback_api: FallbackAPISettings = Field(default_factory=FallbackAPISettings)
    email: EmailSettings = Field(default_factory=EmailSettings)
    scheduler: SchedulerSettings = Field(default_factory=SchedulerSettings)
    documents: DocumentSettings = Field(default_factory=DocumentSettings)
    
    class Config:
        env_prefix = "FREELANCE_AGENT_"
    
    @classmethod
    def get_settings_path(cls) -> Path:
        return APP_DATA_DIR / "settings.json"
    
    @classmethod
    def load(cls) -> "AppSettings":
        """Load settings from disk."""
        settings_path = cls.get_settings_path()
        if settings_path.exists():
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return cls(**data)
        return cls()
    
    def save(self) -> None:
        """Save settings to disk."""
        settings_path = self.get_settings_path()
        with open(settings_path, "w", encoding="utf-8") as f:
            json.dump(self.model_dump(), f, indent=2)


class SecureCredentialStore:
    """
    Secure credential storage using Windows Credential Manager via keyring.
    Never stores passwords in plain text.
    """
    
    SERVICE_NAME = APP_NAME
    
    @classmethod
    def store_email_password(cls, password: str) -> None:
        """Store email app password securely."""
        keyring.set_password(cls.SERVICE_NAME, "email_password", password)
    
    @classmethod
    def get_email_password(cls) -> Optional[str]:
        """Retrieve email app password."""
        return keyring.get_password(cls.SERVICE_NAME, "email_password")
    
    @classmethod
    def delete_email_password(cls) -> None:
        """Delete stored email password."""
        try:
            keyring.delete_password(cls.SERVICE_NAME, "email_password")
        except keyring.errors.PasswordDeleteError:
            pass
    
    @classmethod
    def store_api_key(cls, provider: str, api_key: str) -> None:
        """Store fallback API key securely."""
        keyring.set_password(cls.SERVICE_NAME, f"api_key_{provider}", api_key)
    
    @classmethod
    def get_api_key(cls, provider: str) -> Optional[str]:
        """Retrieve fallback API key."""
        return keyring.get_password(cls.SERVICE_NAME, f"api_key_{provider}")
    
    @classmethod
    def delete_api_key(cls, provider: str) -> None:
        """Delete stored API key."""
        try:
            keyring.delete_password(cls.SERVICE_NAME, f"api_key_{provider}")
        except keyring.errors.PasswordDeleteError:
            pass


# Create necessary directories
def ensure_directories() -> None:
    """Ensure all required directories exist."""
    settings = AppSettings.load()
    Path(settings.documents.templates_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.documents.output_dir).mkdir(parents=True, exist_ok=True)
    (APP_DATA_DIR / "data").mkdir(parents=True, exist_ok=True)
