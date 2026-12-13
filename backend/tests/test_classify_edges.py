"""Classifier corners the row fixtures leave open, and its purity (D7).

The one-fixture-per-row coverage lives in ``test_classify``; what is added
here: a repository carrying two weights formats at once, the second spelling
of the ``hf_quant_config.json`` signal, and the proof that ``classify`` is a
pure function of its inputs.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from hugging_raid.archive.manifest import (
    ArchivedFile,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
)
from hugging_raid.classify import Classification, classify

ReadFile = Callable[[str], str | None]

REV = "c" * 40
SHA = "d" * 64


def _manifest(files: list[str]) -> Manifest:
    """A manifest whose archived files are named *files*, each one byte."""
    return Manifest(
        repo_id="org/model",
        requested_revision="main",
        revision=REV,
        archived_at="2026-11-25T12:00:00+00:00",
        upstream_files=[UpstreamFile(path=path, size=1) for path in files],
        files=[ArchivedFile(path=path, size=1, sha256=SHA) for path in files],
        total_size=len(files),
        hub=HubBlock(),
        tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
    )


def _classify(files: list[str], repo_files: dict[str, str] | None = None) -> Classification:
    reader: ReadFile = (repo_files or {}).get
    return classify(_manifest(files), reader)


def _config(payload: dict[str, Any]) -> str:
    return json.dumps(payload)


def test_a_repository_with_both_safetensors_and_gguf_yields_both_and_the_quant() -> None:
    result = _classify(["model-00001.safetensors", "model-Q4_K_M.gguf"])
    assert result.format == ["gguf", "safetensors"]
    assert result.quantization == ["Q4_K_M"]
    assert result.runtime == ["llama.cpp"]


def test_hf_quant_config_json_top_level_format_also_names_fp8() -> None:
    top_level = _config({"format": "FP8"})
    assert _classify(["m.safetensors"], {"hf_quant_config.json": top_level}).quantization == ["fp8"]


def test_quantization_format_outranks_a_top_level_format() -> None:
    both = _config({"quantization": {"format": "nvfp4"}, "format": "fp8"})
    assert _classify(["m.safetensors"], {"hf_quant_config.json": both}).quantization == ["nvfp4"]


def test_classify_is_pure_and_reads_the_same_files_the_same_way_every_time() -> None:
    calls: list[str] = []
    files = {
        "config.json": _config(
            {
                "model_type": "llama",
                "torch_dtype": "bfloat16",
                "quantization_config": {"quant_method": "gptq"},
            }
        ),
        "model_index.json": _config({"_class_name": "StableDiffusionPipeline"}),
    }

    def counting_read(name: str) -> str | None:
        calls.append(name)
        return files.get(name)

    manifest = _manifest(["m.safetensors"])
    before = manifest.model_dump()

    first = classify(manifest, counting_read)
    halfway = len(calls)
    second = classify(manifest, counting_read)

    assert first == second, "the same manifest and files give the same answer (D7)"
    assert calls[:halfway] == calls[halfway:], "the second call reads exactly what the first did"
    assert manifest.model_dump() == before, "classify stores nothing in the manifest"
