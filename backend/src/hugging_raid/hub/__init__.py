"""The only package that talks to the Hub (AGENTS.md, rule 6).

`contract.py` defines the interface the rest of the app depends on, and imports
nothing from `huggingface_hub`. The implementation in `client.py` is the single
importer of the library in this codebase.
"""
