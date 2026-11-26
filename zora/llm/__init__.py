from zora.llm.base import LLMProvider
from zora.llm.groq_provider import GroqProvider


def build_provider(config) -> GroqProvider:
    """Build a GroqProvider from ZoraConfig."""
    return GroqProvider(api_key=config.groq_api_key, model=config.groq_model)


__all__ = ["LLMProvider", "GroqProvider", "build_provider"]
