"""The classifier: one fixture per row of MILESTONES.md section 4 (D7).

The later tests cover the ways untrusted repository JSON can be wrong
(AGENTS.md rule 8). Pure by design: the caller owns the I/O, so every test is
an in-memory manifest and a dict of file texts.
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

REV = "a" * 40
SHA = "b" * 64


def _manifest(
    files: list[str], *, repo_id: str = "org/model", hub: HubBlock | None = None
) -> Manifest:
    """A manifest whose archived files are named *files*, each one byte."""
    return Manifest(
        repo_id=repo_id,
        requested_revision="main",
        revision=REV,
        archived_at="2026-11-25T12:00:00+00:00",
        upstream_files=[UpstreamFile(path=path, size=1) for path in files],
        files=[ArchivedFile(path=path, size=1, sha256=SHA) for path in files],
        total_size=len(files),
        hub=hub if hub is not None else HubBlock(),
        tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
    )


def _reader(files: dict[str, str]) -> ReadFile:
    """A read_file that serves *files* and reports anything else as absent."""

    def read(name: str) -> str | None:
        return files.get(name)

    return read


def _classify(
    files: list[str],
    repo_files: dict[str, str] | None = None,
    *,
    repo_id: str = "org/model",
    hub: HubBlock | None = None,
) -> Classification:
    return classify(
        _manifest(files, repo_id=repo_id, hub=hub),
        _reader(repo_files if repo_files is not None else {}),
    )


def _config(payload: dict[str, Any]) -> str:
    return json.dumps(payload)


# -- format: section 4, rows 1-4 -----------------------------------------------


def test_row_format_gguf() -> None:
    assert _classify(["model-q4_k_m.gguf"]).format == ["gguf"]


def test_row_format_safetensors() -> None:
    assert _classify(["model.safetensors"]).format == ["safetensors"]


def test_row_format_pytorch() -> None:
    # Four suffixes, one value: the axis is deduplicated.
    assert _classify(["a.bin", "b.pt", "c.pth", "d.ckpt"]).format == ["pytorch"]


def test_row_format_onnx() -> None:
    assert _classify(["model.onnx"]).format == ["onnx"]


def test_format_suffixes_are_case_insensitive_and_nested() -> None:
    assert _classify(["sub/dir/MODEL.GGUF", "Weird.SAFETENSORS"]).format == [
        "gguf",
        "safetensors",
    ]


def test_several_formats_on_one_repository() -> None:
    # D7: one repository can hold several values on each axis, sorted.
    assert _classify(["m.onnx", "m.safetensors", "m.gguf"]).format == [
        "gguf",
        "onnx",
        "safetensors",
    ]


# -- quantization: section 4, rows 5-9 ------------------------------------------


def test_row_quantization_gguf_suffix() -> None:
    assert _classify(["Qwen2.5-7B-Instruct-Q4_K_M.gguf"]).quantization == ["Q4_K_M"]
    assert _classify(["model-q8_0.gguf"]).quantization == ["Q8_0"]


def test_row_quantization_gguf_iq_and_float_suffixes() -> None:
    assert _classify(["a-IQ4_XS.gguf", "b-BF16.gguf", "c-F16.gguf", "d-F32.gguf"]).quantization == [
        "BF16",
        "F16",
        "F32",
        "IQ4_XS",
    ]


def test_row_quantization_gguf_l_variant() -> None:
    assert _classify(["model-Q3_K_L.gguf"]).quantization == ["Q3_K_L"]


def test_quantization_suffix_is_case_insensitive() -> None:
    assert _classify(["model.q4_k_m.gguf"]).quantization == ["Q4_K_M"]


def test_a_split_gguf_keeps_its_quantization_suffix() -> None:
    assert _classify(["model-Q4_K_M-00001-of-00003.gguf"]).quantization == ["Q4_K_M"]


def test_a_gguf_without_a_quant_suffix_adds_nothing() -> None:
    assert _classify(["stories260K.gguf", "readme.gguf"]).quantization == ["unknown"]


def test_row_quantization_named_by_hf_quant_config() -> None:
    nvfp4 = _config({"quantization": {"format": "nvfp4", "algo": "NVFP4A"}})
    fp8 = _config({"quantization": {"format": "FP8"}})
    assert _classify(["m.safetensors"], {"hf_quant_config.json": nvfp4}).quantization == ["nvfp4"]
    assert _classify(["m.safetensors"], {"hf_quant_config.json": fp8}).quantization == ["fp8"]


def test_row_quantization_repo_name_suffix() -> None:
    assert _classify(
        ["m.safetensors"], repo_id="nvidia/Meta-Llama-3.1-8B-Instruct-FP8"
    ).quantization == ["fp8"]
    assert _classify(["m.safetensors"], repo_id="org/Something-NVFP4").quantization == ["nvfp4"]
    # The suffix is not case-sensitive, and a name without the suffix says nothing.
    assert _classify(["m.safetensors"], repo_id="org/llama-fp8").quantization == ["fp8"]
    assert _classify(["m.safetensors"], repo_id="org/fp8").quantization == ["unknown"]


def test_an_unknown_named_format_is_not_a_label() -> None:
    named = _config({"quantization": {"format": "modelopt"}})
    assert _classify(["m.safetensors"], {"hf_quant_config.json": named}).quantization == ["unknown"]


def test_row_quantization_quant_method() -> None:
    for method, label in (
        ("awq", "awq"),
        ("gptq", "gptq"),
        ("compressed-tensors", "compressed-tensors"),
    ):
        config = _config({"quantization_config": {"quant_method": method}})
        assert _classify(["m.safetensors"], {"config.json": config}).quantization == [label]


def test_row_quantization_bitsandbytes_carries_the_bits() -> None:
    four = _config({"quantization_config": {"quant_method": "bitsandbytes", "bits": 4}})
    eight = _config({"quantization_config": {"quant_method": "bitsandbytes", "bits": 8}})
    assert _classify(["m.safetensors"], {"config.json": four}).quantization == ["bitsandbytes-4bit"]
    assert _classify(["m.safetensors"], {"config.json": eight}).quantization == [
        "bitsandbytes-8bit"
    ]


def test_bitsandbytes_without_bits_is_plain() -> None:
    plain = _config({"quantization_config": {"quant_method": "bitsandbytes"}})
    assert _classify(["m.safetensors"], {"config.json": plain}).quantization == ["bitsandbytes"]


def test_bitsandbytes_bits_from_the_legacy_flags() -> None:
    legacy = _config(
        {"quantization_config": {"quant_method": "bitsandbytes", "load_in_4bit": True}}
    )
    assert _classify(["m.safetensors"], {"config.json": legacy}).quantization == [
        "bitsandbytes-4bit"
    ]


def test_row_quantization_mlx() -> None:
    mlx = _config({"quantization": {"group_size": 64, "bits": 4}})
    assert _classify(["m.safetensors"], {"config.json": mlx}).quantization == ["mlx-4bit"]


def test_mlx_quantization_without_bits_adds_nothing() -> None:
    empty = _config({"quantization": {"group_size": 64}})
    assert _classify(["m.safetensors"], {"config.json": empty}).quantization == ["unknown"]


def test_row_quantization_dtype() -> None:
    older = _config({"torch_dtype": "bfloat16"})
    newer = _config({"dtype": "float16"})
    assert _classify(["m.safetensors"], {"config.json": older}).quantization == ["bf16"]
    assert _classify(["m.safetensors"], {"config.json": newer}).quantization == ["fp16"]
    both = _config({"torch_dtype": "float32", "dtype": "bfloat16"})
    assert _classify(["m.safetensors"], {"config.json": both}).quantization == ["bf16", "fp32"]


def test_a_dtype_outside_the_table_adds_nothing() -> None:
    exotic = _config({"torch_dtype": "float8_e4m3fn"})
    assert _classify(["m.safetensors"], {"config.json": exotic}).quantization == ["unknown"]


def test_row_quantization_parameter_dtypes_in_the_hub_card() -> None:
    hub = HubBlock(card={"safetensors": {"parameters": {"F16": 1000, "BF16": 5}}})
    assert _classify(["m.safetensors"], hub=hub).quantization == ["bf16", "fp16"]


def test_a_card_of_another_shape_adds_nothing() -> None:
    hub = HubBlock(card={"safetensors": {"total": 1000}, "license": "mit"})
    assert _classify(["m.safetensors"], hub=hub).quantization == ["unknown"]


# -- runtime: section 4, rows 10-13 ----------------------------------------------


def test_row_runtime_mlx_by_library_name() -> None:
    assert _classify(["m.safetensors"], hub=HubBlock(library_name="mlx")).runtime == ["mlx"]


def test_row_runtime_mlx_by_namespace() -> None:
    assert _classify(["m.safetensors"], repo_id="mlx-community/Llama-3.2-1B").runtime == ["mlx"]


def test_row_runtime_diffusers_by_model_index() -> None:
    index = _config({"_class_name": "StableDiffusionPipeline"})
    assert _classify(["m.safetensors"], {"model_index.json": index}).runtime == ["diffusers"]


def test_row_runtime_diffusers_by_library_name() -> None:
    assert _classify(["m.safetensors"], hub=HubBlock(library_name="diffusers")).runtime == [
        "diffusers"
    ]


def test_row_runtime_transformers_by_model_type() -> None:
    config = _config({"model_type": "llama"})
    assert _classify(["m.safetensors"], {"config.json": config}).runtime == ["transformers"]


def test_model_type_does_not_override_a_stronger_runtime_signal() -> None:
    config = _config({"model_type": "llama"})
    mlx = _classify(["m.safetensors"], {"config.json": config}, hub=HubBlock(library_name="mlx"))
    assert mlx.runtime == ["mlx"]
    index = _config({"_class_name": "StableDiffusionPipeline"})
    diffusers = _classify(["m.safetensors"], {"config.json": config, "model_index.json": index})
    assert diffusers.runtime == ["diffusers"]


def test_row_runtime_llama_cpp_is_a_hint_from_the_format() -> None:
    assert _classify(["model-Q8_0.gguf"]).runtime == ["llama.cpp"]


def test_llama_cpp_accompanies_a_stronger_signal_instead_of_overriding_it() -> None:
    # A GGUF repository that still carries a config.json keeps both labels.
    config = _config({"model_type": "llama"})
    assert _classify(["model-Q8_0.gguf"], {"config.json": config}).runtime == [
        "llama.cpp",
        "transformers",
    ]


# -- nothing matched, and the shape of the answer ---------------------------------


def test_no_signal_at_all_is_unknown_on_every_axis() -> None:
    assert _classify(["README.md"]) == Classification(
        format=["unknown"], quantization=["unknown"], runtime=["unknown"]
    )


def test_an_empty_archive_is_unknown_on_every_axis() -> None:
    assert _classify([]) == Classification(
        format=["unknown"], quantization=["unknown"], runtime=["unknown"]
    )


def test_axes_are_sorted_and_deduplicated() -> None:
    classification = _classify(
        ["m.safetensors", "w.gguf", "v-Q8_0.gguf"], hub=HubBlock(library_name="diffusers")
    )
    assert classification.format == ["gguf", "safetensors"]
    assert classification.quantization == ["Q8_0"]
    assert classification.runtime == ["diffusers", "llama.cpp"]


# -- untrusted repository content degrades, never raises (AGENTS.md rule 8) -------


def test_broken_json_is_a_signal_absent() -> None:
    broken = {"config.json": "{not json", "hf_quant_config.json": "", "model_index.json": "["}
    assert _classify(["m.safetensors"], broken) == Classification(
        format=["safetensors"], quantization=["unknown"], runtime=["unknown"]
    )


def test_json_that_is_not_an_object_is_a_signal_absent() -> None:
    for name in ("config.json", "hf_quant_config.json", "model_index.json"):
        for text in ("[1, 2]", '"a string"', "42", "null"):
            classification = _classify(["m.safetensors"], {name: text})
            assert classification.quantization == ["unknown"]
            assert classification.runtime == ["unknown"]


def test_a_raising_read_file_is_taken_as_absent() -> None:
    def explode(name: str) -> str | None:
        raise OSError("disk gone")

    assert classify(_manifest(["m.safetensors"]), explode) == Classification(
        format=["safetensors"], quantization=["unknown"], runtime=["unknown"]
    )


def test_a_non_string_from_read_file_is_taken_as_absent() -> None:  # type: ignore[unused-ignore]
    def lies(name: str) -> str | None:
        return b"bytes"  # type: ignore[return-value]

    assert classify(_manifest(["m.safetensors"]), lies).format == ["safetensors"]


def test_only_the_three_known_files_are_ever_read() -> None:
    asked: list[str] = []

    def read(name: str) -> str | None:
        asked.append(name)
        return None

    classify(_manifest(["m.gguf"]), read)
    assert set(asked) == {"config.json", "hf_quant_config.json", "model_index.json"}


def test_values_that_are_the_wrong_type_are_ignored() -> None:
    # Strings where numbers belong, numbers where strings belong, None everywhere.
    config = _config(
        {
            "quantization_config": {"quant_method": 7, "bits": "four"},
            "quantization": {"bits": "4"},
            "torch_dtype": 16,
            "model_type": "",
        }
    )
    assert _classify(["m.safetensors"], {"config.json": config}) == Classification(
        format=["safetensors"], quantization=["unknown"], runtime=["unknown"]
    )


def test_a_bool_is_not_a_bit_width() -> None:
    config = _config({"quantization": {"bits": True}})
    assert _classify(["m.safetensors"], {"config.json": config}).quantization == ["unknown"]
