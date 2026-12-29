"""Provider selection. Specialist-reviewed units win; then the LLM (if an API key is configured); then the heuristic fallback."""
import os
from . import units, content, config


class ChainProvider:
    def __init__(self, providers):
        self.providers = providers; self.name = "chain"; self.confidence = 0.0

    def generate(self, ctx):
        last = None
        for p in self.providers:
            try:
                out = p.generate(ctx)
                if units.validate_units(ctx, out): raise ValueError("; ".join(units.validate_units(ctx, out)))
                self.name, self.confidence = p.name, p.confidence
                return out
            except Exception as e:
                last = e
        raise last


def llm_available():
    return bool(os.environ.get(config.LLM_API_KEY_ENV))


def unit_provider(reviewed_dir="data/reviewed"):
    ps = []
    if os.path.isdir(reviewed_dir): ps.append(units.ReviewedFileProvider(reviewed_dir))
    if llm_available(): ps.append(units.LLMProvider())
    ps.append(units.HeuristicProvider())
    return ChainProvider(ps)


def _transport():
    return units.LLMProvider()._http


def lesson_llm():
    return content.LLMContent(_transport()) if llm_available() else None


def notes_llm():
    return content.LLMNotes(_transport()) if llm_available() else None
