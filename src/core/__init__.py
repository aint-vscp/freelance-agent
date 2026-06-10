"""Core module initialization."""

from .brain import LocalBrain, OllamaManager, LLMProvider, LLMResponse
from .template_parser import (
    TemplateParser,
    TemplateAnalyzer,
    TemplateManager,
    TemplateMetadata,
    PlaceholderInfo,
    OutputFormat,
)

__all__ = [
    "LocalBrain",
    "OllamaManager",
    "LLMProvider",
    "LLMResponse",
    "TemplateParser",
    "TemplateAnalyzer",
    "TemplateManager",
    "TemplateMetadata",
    "PlaceholderInfo",
    "OutputFormat",
]
