import dspy
from dotenv import load_dotenv

from src.dspy_modules.llm_calls import LoggedLM
from src.llm_settings import LlmSettings, llm_settings

# Load environment variables once
load_dotenv()


def build_lm(s: LlmSettings) -> dspy.LM:
    limits = dict(retries=s.retries, timeout_s=s.timeout_s)
    if s.provider == "openai":
        return LoggedLM(f"openai/{s.model}", api_base=s.base_url, api_key=s.api_key, **limits)
    return LoggedLM(f"ollama_chat/{s.model}", api_base=s.base_url, api_key="", num_ctx=s.num_ctx, **limits)


def configure_dspy():
    """
    Configures the shared DSPy Language Model (LM) for the application.
    Returns the configured LM instance.
    """
    s = llm_settings()
    print(f"[Config] Initializing shared DSPy LM: {s.provider} {s.base_url} -> {s.model} (ctx={s.num_ctx}, timeout={s.timeout_s:g}s, retries={s.retries})")
    lm = build_lm(s)
    dspy.configure(lm=lm)
    return lm

# Singleton instance
shared_lm = configure_dspy()
