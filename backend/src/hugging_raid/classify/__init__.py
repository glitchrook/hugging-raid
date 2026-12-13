"""The classifier: format, quantization and runtime, derived from a manifest (D7).

Nothing is derived at archive time and nothing is stored: `classify` recomputes
the three axes each time the UI reads a model, so labels can improve without
touching the archive. Nothing in this package imports `huggingface_hub`
(AGENTS.md, rule 6); it reads only what the manifest says and the small JSON
files the caller hands it.
"""

from hugging_raid.classify.classifier import Classification, classify

__all__ = ["Classification", "classify"]
