"""
LocalBrain - The AI Engine.
Wraps Ollama for local LLM inference with fallback to cloud APIs.
"""

import asyncio
import subprocess
import shutil
from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional, AsyncGenerator, Any
import logging
import httpx
import psutil

try:
    import ollama
    from ollama import AsyncClient as OllamaAsyncClient
    OLLAMA_AVAILABLE = True
except ImportError:
    OLLAMA_AVAILABLE = False

try:
    from openai import AsyncOpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

from src.config import AppSettings, SecureCredentialStore

logger = logging.getLogger(__name__)


class LLMProvider(str, Enum):
    """Available LLM providers."""
    OLLAMA = "ollama"
    OPENAI = "openai"
    GEMINI = "gemini"


@dataclass
class LLMResponse:
    """Standardized LLM response."""
    content: str
    model: str
    provider: LLMProvider
    tokens_used: Optional[int] = None
    finish_reason: Optional[str] = None


class BaseLLMClient(ABC):
    """Abstract base class for LLM clients."""
    
    @abstractmethod
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """Generate a response from the LLM."""
        pass
    
    @abstractmethod
    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """Stream a response from the LLM."""
        pass
    
    @abstractmethod
    async def is_available(self) -> bool:
        """Check if the LLM client is available."""
        pass


class OllamaClient(BaseLLMClient):
    """Ollama local LLM client."""
    
    def __init__(self, host: str = "http://localhost:11434", model: str = "llama3"):
        self.host = host
        self.model = model
        self._client: Optional[OllamaAsyncClient] = None
    
    @property
    def client(self) -> OllamaAsyncClient:
        if self._client is None:
            self._client = OllamaAsyncClient(host=self.host)
        return self._client
    
    async def is_available(self) -> bool:
        """Check if Ollama is running and the model is available."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(f"{self.host}/api/tags")
                if response.status_code == 200:
                    models = response.json().get("models", [])
                    return any(m.get("name", "").startswith(self.model) for m in models)
            return False
        except Exception as e:
            logger.debug(f"Ollama availability check failed: {e}")
            return False
    
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """Generate a response using Ollama."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        response = await self.client.chat(
            model=self.model,
            messages=messages,
            options={
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        )
        
        return LLMResponse(
            content=response["message"]["content"],
            model=self.model,
            provider=LLMProvider.OLLAMA,
            tokens_used=response.get("eval_count"),
            finish_reason=response.get("done_reason", "stop"),
        )
    
    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """Stream a response using Ollama."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        async for chunk in await self.client.chat(
            model=self.model,
            messages=messages,
            stream=True,
            options={
                "temperature": temperature,
                "num_predict": max_tokens,
            }
        ):
            if chunk.get("message", {}).get("content"):
                yield chunk["message"]["content"]


class OpenAIClient(BaseLLMClient):
    """OpenAI fallback client."""
    
    def __init__(self, api_key: str, model: str = "gpt-4o-mini"):
        self.model = model
        self._client = AsyncOpenAI(api_key=api_key)
    
    async def is_available(self) -> bool:
        """Check if OpenAI API is available."""
        try:
            # Simple availability check
            await self._client.models.list()
            return True
        except Exception as e:
            logger.debug(f"OpenAI availability check failed: {e}")
            return False
    
    async def generate(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> LLMResponse:
        """Generate a response using OpenAI."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        response = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        
        return LLMResponse(
            content=response.choices[0].message.content or "",
            model=self.model,
            provider=LLMProvider.OPENAI,
            tokens_used=response.usage.total_tokens if response.usage else None,
            finish_reason=response.choices[0].finish_reason,
        )
    
    async def generate_stream(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
    ) -> AsyncGenerator[str, None]:
        """Stream a response using OpenAI."""
        messages = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        
        stream = await self._client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
        )
        
        async for chunk in stream:
            if chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content


class LocalBrain:
    """
    The Brain - Main LLM interface with automatic fallback.
    
    Provides a unified interface to interact with LLMs, automatically
    falling back from local Ollama to cloud APIs if needed.
    """
    
    # System prompts for different tasks
    SYSTEM_PROMPTS = {
        "default": """You are a professional business assistant helping with client management, 
document generation, and communication. Be concise, professional, and helpful.""",
        
        "document_generation": """You are a professional document writer. Generate content that is:
- Professional and business-appropriate
- Clear and well-structured
- Tailored to the specific document type (contract, invoice, proposal, etc.)
- Ready to be placed into a formatted template

Do not include placeholder markers like {{}} - provide actual content based on the context given.""",
        
        "email_parsing": """You are an email analysis assistant. Analyze emails to:
- Identify the sender's intent (meeting request, question, complaint, etc.)
- Extract key information (dates, times, names, amounts)
- Determine urgency level
- Suggest appropriate response actions

Return your analysis in a structured JSON format.""",
        
        "meeting_scheduling": """You are a scheduling assistant. Help with:
- Proposing available meeting times
- Drafting professional meeting confirmations
- Handling rescheduling requests
- Managing calendar conflicts

Be professional and accommodate timezone differences when relevant.""",
    }
    
    def __init__(self, settings: Optional[AppSettings] = None):
        self.settings = settings or AppSettings.load()
        self._ollama_client: Optional[OllamaClient] = None
        self._fallback_client: Optional[BaseLLMClient] = None
        self._active_client: Optional[BaseLLMClient] = None
    
    async def initialize(self) -> bool:
        """
        Initialize the brain, selecting the best available LLM.
        Returns True if at least one LLM is available.
        """
        # Try Ollama first (local, preferred)
        if OLLAMA_AVAILABLE and self.settings.ollama.is_installed:
            self._ollama_client = OllamaClient(
                host=self.settings.ollama.host,
                model=self.settings.ollama.model,
            )
            if await self._ollama_client.is_available():
                self._active_client = self._ollama_client
                logger.info(f"Using Ollama with model: {self.settings.ollama.model}")
                return True
        
        # Try fallback API
        fallback = self.settings.fallback_api
        if fallback.provider == "openai" and OPENAI_AVAILABLE:
            api_key = SecureCredentialStore.get_api_key("openai")
            if api_key:
                self._fallback_client = OpenAIClient(api_key=api_key, model=fallback.model or "gpt-4o-mini")
                if await self._fallback_client.is_available():
                    self._active_client = self._fallback_client
                    logger.info(f"Using OpenAI fallback with model: {fallback.model}")
                    return True
        
        logger.warning("No LLM available. Please configure Ollama or a fallback API.")
        return False
    
    @property
    def is_ready(self) -> bool:
        """Check if the brain has an active LLM client."""
        return self._active_client is not None
    
    @property
    def current_provider(self) -> Optional[LLMProvider]:
        """Get the current active provider."""
        if isinstance(self._active_client, OllamaClient):
            return LLMProvider.OLLAMA
        elif isinstance(self._active_client, OpenAIClient):
            return LLMProvider.OPENAI
        return None
    
    async def think(
        self,
        prompt: str,
        task_type: str = "default",
        temperature: float = 0.7,
        max_tokens: int = 2048,
        custom_system_prompt: Optional[str] = None,
    ) -> LLMResponse:
        """
        Generate a response from the LLM.
        
        Args:
            prompt: The user prompt/question.
            task_type: Type of task (uses predefined system prompts).
            temperature: Creativity level (0.0 = deterministic, 1.0 = creative).
            max_tokens: Maximum response length.
            custom_system_prompt: Override the default system prompt.
        
        Returns:
            LLMResponse with the generated content.
        
        Raises:
            RuntimeError: If no LLM is available.
        """
        if not self._active_client:
            raise RuntimeError("No LLM available. Call initialize() first.")
        
        system_prompt = custom_system_prompt or self.SYSTEM_PROMPTS.get(task_type, self.SYSTEM_PROMPTS["default"])
        
        return await self._active_client.generate(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
    
    async def think_stream(
        self,
        prompt: str,
        task_type: str = "default",
        temperature: float = 0.7,
        max_tokens: int = 2048,
        custom_system_prompt: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """Stream a response from the LLM."""
        if not self._active_client:
            raise RuntimeError("No LLM available. Call initialize() first.")
        
        system_prompt = custom_system_prompt or self.SYSTEM_PROMPTS.get(task_type, self.SYSTEM_PROMPTS["default"])
        
        async for chunk in self._active_client.generate_stream(
            prompt=prompt,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            yield chunk


class OllamaManager:
    """
    Manages Ollama installation and model management.
    Used during onboarding to set up the local LLM.
    """
    
    OLLAMA_DOWNLOAD_URL = "https://ollama.com/download/OllamaSetup.exe"
    
    # Model recommendations based on system RAM
    MODEL_RECOMMENDATIONS = {
        8: "llama3.2:1b",    # 8GB RAM: Small model
        16: "llama3.2:3b",   # 16GB RAM: Medium model  
        32: "llama3",        # 32GB+ RAM: Full model
        64: "llama3:70b",    # 64GB+ RAM: Large model
    }
    
    @staticmethod
    def is_installed() -> bool:
        """Check if Ollama is installed on the system."""
        return shutil.which("ollama") is not None
    
    @staticmethod
    def get_recommended_model() -> str:
        """Get recommended model based on system RAM."""
        ram_gb = psutil.virtual_memory().total / (1024 ** 3)
        
        for threshold, model in sorted(OllamaManager.MODEL_RECOMMENDATIONS.items(), reverse=True):
            if ram_gb >= threshold:
                return model
        
        return "llama3.2:1b"  # Fallback to smallest model
    
    @staticmethod
    def get_system_info() -> dict:
        """Get system information for model selection."""
        mem = psutil.virtual_memory()
        return {
            "total_ram_gb": round(mem.total / (1024 ** 3), 1),
            "available_ram_gb": round(mem.available / (1024 ** 3), 1),
            "cpu_count": psutil.cpu_count(),
            "recommended_model": OllamaManager.get_recommended_model(),
        }
    
    @staticmethod
    async def check_ollama_running() -> bool:
        """Check if Ollama server is running."""
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get("http://localhost:11434/api/tags")
                return response.status_code == 200
        except Exception:
            return False
    
    @staticmethod
    async def list_models() -> list[dict]:
        """List available Ollama models."""
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                response = await client.get("http://localhost:11434/api/tags")
                if response.status_code == 200:
                    return response.json().get("models", [])
        except Exception as e:
            logger.error(f"Failed to list models: {e}")
        return []
    
    @staticmethod
    async def pull_model(model_name: str, progress_callback=None) -> bool:
        """
        Pull a model from Ollama registry.
        
        Args:
            model_name: Name of the model to pull.
            progress_callback: Optional callback(status, completed, total) for progress updates.
        
        Returns:
            True if successful, False otherwise.
        """
        try:
            async with httpx.AsyncClient(timeout=None) as client:
                async with client.stream(
                    "POST",
                    "http://localhost:11434/api/pull",
                    json={"name": model_name},
                ) as response:
                    async for line in response.aiter_lines():
                        if line:
                            import json
                            data = json.loads(line)
                            status = data.get("status", "")
                            completed = data.get("completed", 0)
                            total = data.get("total", 0)
                            
                            if progress_callback:
                                progress_callback(status, completed, total)
                            
                            if data.get("error"):
                                logger.error(f"Model pull error: {data['error']}")
                                return False
            return True
        except Exception as e:
            logger.error(f"Failed to pull model: {e}")
            return False
    
    @staticmethod
    def start_ollama() -> bool:
        """Attempt to start Ollama server."""
        import os
        
        try:
            # Method 1: Try to start via the Ollama app (Windows installed version)
            # Ollama on Windows installs to %LOCALAPPDATA%\Programs\Ollama
            local_app_data = os.environ.get("LOCALAPPDATA", "")
            ollama_exe_paths = [
                os.path.join(local_app_data, "Programs", "Ollama", "ollama.exe"),
                os.path.join(local_app_data, "Ollama", "ollama.exe"),
                shutil.which("ollama"),
            ]
            
            ollama_exe = None
            for path in ollama_exe_paths:
                if path and os.path.exists(path):
                    ollama_exe = path
                    break
            
            if ollama_exe:
                # Start Ollama serve in background
                subprocess.Popen(
                    [ollama_exe, "serve"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                )
                logger.info(f"Started Ollama from: {ollama_exe}")
                return True
            
            # Method 2: Try the Ollama app launcher (starts the tray app)
            ollama_app_paths = [
                os.path.join(local_app_data, "Programs", "Ollama", "Ollama.exe"),
                os.path.join(os.environ.get("PROGRAMFILES", ""), "Ollama", "Ollama.exe"),
            ]
            
            for app_path in ollama_app_paths:
                if os.path.exists(app_path):
                    subprocess.Popen(
                        [app_path],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                    )
                    logger.info(f"Started Ollama app from: {app_path}")
                    return True
            
            # Method 3: Fallback to command line
            subprocess.Popen(
                ["ollama", "serve"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                shell=True,
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
            )
            return True
            
        except Exception as e:
            logger.error(f"Failed to start Ollama: {e}")
            return False
    
    @staticmethod
    def is_ollama_app_installed() -> bool:
        """Check if Ollama desktop app is installed (Windows)."""
        import os
        local_app_data = os.environ.get("LOCALAPPDATA", "")
        paths_to_check = [
            os.path.join(local_app_data, "Programs", "Ollama", "Ollama.exe"),
            os.path.join(local_app_data, "Programs", "Ollama", "ollama.exe"),
            os.path.join(local_app_data, "Ollama", "ollama.exe"),
        ]
        return any(os.path.exists(p) for p in paths_to_check) or shutil.which("ollama") is not None
