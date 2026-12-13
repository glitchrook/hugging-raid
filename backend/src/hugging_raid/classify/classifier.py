"""Derive format, quantization and runtime from a manifest (D7, MILESTONES.md §4).

Nothing derived is stored (D7): `classify` recomputes the three axes from the
manifest every time it is called, so a label can improve without touching the
archive. The table in MILESTONES.md section 4 is the specification; each signal
below names the row it implements.

Decisions this first version makes, where the table leaves room:

* The format and the GGUF quantization are read from the *archived* files
  (`manifest.files`): the card describes what is on disk, and a partial archive
  of one GGUF out of twelve is a GGUF archive (D8).
* A split GGUF keeps its quantization: `-00001-of-00003` after the quant
  suffix is stripped before the suffix is matched, because every shard of one
  repository carries the same quantization.
* A bitsandbytes `quant_method` is labelled `bitsandbytes-<bits>bit` when the
  bit width is known (from `bits`, or the legacy `load_in_4bit`/`load_in_8bit`
  booleans) and plain `bitsandbytes` when it is not.
* MLX quantization is labelled `mlx-<bits>bit`, so the axis stays distinct from
  the *runtime* called mlx. `group_size` is accepted beside `bits` but is not
  required: newer MLX configs omit it while `bits` is always there.
* dtypes are accepted under both `torch_dtype` (older transformers) and `dtype`
  (newer); only `bf16`, `fp16` and `fp32` are labels the table names, so other
  torch dtypes are ignored rather than guessed.
* The parameter dtypes in `hub.card` are read from
  `card["safetensors"]["parameters"]`, the shape the Hub's metadata has when the
  archive captured `safetensors.parameters`; anything else in the card is
  ignored.

Repository content is untrusted data (AGENTS.md rule 8, D15): every JSON file
is parsed defensively, and a file that is missing, not JSON, or not an object is
a signal absent — never an error.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import PurePosixPath
from typing import Any, Final

from pydantic import BaseModel, Field

from hugging_raid.archive.manifest import Manifest

#: Reads a small repository file by its repository path and returns its text,
#: or None when it is absent. The caller owns the I/O, and its convention is to
#: cap a file at 1 MiB; the classifier only ever sees strings or None.
ReadFile = Callable[[str], str | None]

#: The single value an axis keeps when no signal matched (MILESTONES.md §4).
UNKNOWN: Final = "unknown"

#: The repository files the classifier may ask for. Anything else is never read.
CONFIG_JSON: Final = "config.json"
QUANT_CONFIG_JSON: Final = "hf_quant_config.json"
MODEL_INDEX_JSON: Final = "model_index.json"
KNOWN_FILES: Final = frozenset({CONFIG_JSON, QUANT_CONFIG_JSON, MODEL_INDEX_JSON})

#: Format from the file extension, case-insensitive (MILESTONES.md §4, rows 1-4).
_FORMAT_SUFFIXES: Final[dict[str, str]] = {
    ".gguf": "gguf",
    ".safetensors": "safetensors",
    ".bin": "pytorch",
    ".pt": "pytorch",
    ".pth": "pytorch",
    ".ckpt": "pytorch",
    ".onnx": "onnx",
}

#: A GGUF quantization suffix at the end of a file's stem, case-insensitively
#: (§4, row 5): K-quants (`Q4_K_M`, and the `_L` and `_S` variants), legacy
#: quants (`Q8_0`), i-quants (`IQ4_XS`) and the float baselines. The stem is
#: upper-cased before this runs, so the pattern itself needs no flag.
_GGUF_QUANT_TOKEN: Final[re.Pattern[str]] = re.compile(
    r"(?:^|[._-])(Q[0-9]_[A-Z0-9_]+|IQ[0-9]_[A-Z0-9_]+|BF16|F16|F32)$"
)

#: The shard suffix of a split GGUF (`-00001-of-00003`), stripped before the
#: quantization suffix is matched.
_GGUF_SHARD_SUFFIX: Final[re.Pattern[str]] = re.compile(r"-[0-9]+-of-[0-9]+$")

#: What `hf_quant_config.json` may name (§4, row 6). The real files carry it as
#: `quantization.format`; a top-level `format` is accepted too.
_QUANT_FORMAT_LABELS: Final[dict[str, str]] = {"nvfp4": "nvfp4", "fp8": "fp8"}

#: The repository-name fallback of §4, row 6: the name ends in `-NVFP4`/`-FP8`.
_REPO_NAME_SUFFIXES: Final[dict[str, str]] = {"-nvfp4": "nvfp4", "-fp8": "fp8"}

#: What `config.json` -> `quantization_config.quant_method` may say (§4, row 7).
#: bitsandbytes is handled separately, because its label carries the bit width.
_QUANT_METHOD_LABELS: Final[dict[str, str]] = {
    "awq": "awq",
    "gptq": "gptq",
    "compressed-tensors": "compressed-tensors",
}

#: dtypes to labels (§4, row 9). Both spellings of each appear in the wild;
#: anything else is not a value the table names and is ignored.
_DTYPE_LABELS: Final[dict[str, str]] = {
    "bfloat16": "bf16",
    "bf16": "bf16",
    "float16": "fp16",
    "fp16": "fp16",
    "f16": "fp16",
    "float32": "fp32",
    "fp32": "fp32",
    "f32": "fp32",
}


class Classification(BaseModel):
    """The three axes the card shows, each sorted and deduplicated.

    A single `unknown` in a list means no signal matched on that axis
    (MILESTONES.md §4: `unknown` is a valid value). One repository can carry
    several values per axis (D7).
    """

    format: list[str] = Field(default_factory=list)
    quantization: list[str] = Field(default_factory=list)
    runtime: list[str] = Field(default_factory=list)


def classify(manifest: Manifest, read_file: ReadFile) -> Classification:
    """Derive the three axes for one archived model.

    *manifest* is a read manifest; *read_file* fetches one of the small JSON
    files by repository path and returns None when it is absent. This is pure:
    the same manifest and files always give the same answer (D7).
    """
    paths = [archived.path for archived in manifest.files]
    config = _json_object(_read(read_file, CONFIG_JSON))
    fmt = _formats(paths)
    quantization = [
        *_gguf_quantizations(paths),
        *_named_quantizations(_json_object(_read(read_file, QUANT_CONFIG_JSON))),
        *_repo_name_quantizations(manifest.repo_id),
        *_quant_method_quantizations(config),
        *_mlx_quantizations(config),
        *_dtype_quantizations(config),
        *_card_dtype_quantizations(manifest.hub.card),
    ]
    return Classification(
        format=_finished(fmt),
        quantization=_finished(quantization),
        runtime=_finished(_runtimes(manifest, read_file, config, fmt)),
    )


# -- one signal per table row -------------------------------------------------


def _formats(paths: list[str]) -> list[str]:
    """§4 rows 1-4: the file extensions of what was archived."""
    labels: list[str] = []
    for path in paths:
        label = _FORMAT_SUFFIXES.get(PurePosixPath(path).suffix.lower())
        if label is not None:
            labels.append(label)
    return labels


def _gguf_quantizations(paths: list[str]) -> list[str]:
    """§4 row 5: the quantization suffix in a GGUF file's name."""
    labels: list[str] = []
    for path in paths:
        pure = PurePosixPath(path)
        if pure.suffix.lower() != ".gguf":
            continue
        stem = _GGUF_SHARD_SUFFIX.sub("", pure.stem).upper()
        match = _GGUF_QUANT_TOKEN.search(stem)
        if match is not None:
            labels.append(match.group(1))
    return labels


def _named_quantizations(data: dict[str, Any] | None) -> list[str]:
    """§4 row 6: `hf_quant_config.json` names the quantization format."""
    if data is None:
        return []
    quantization = data.get("quantization")
    named = None
    if isinstance(quantization, dict):
        named = _string(quantization.get("format"))
    if named is None:
        named = _string(data.get("format"))
    if named is None:
        return []
    label = _QUANT_FORMAT_LABELS.get(named.strip().lower())
    return [label] if label is not None else []


def _repo_name_quantizations(repo_id: str) -> list[str]:
    """§4 row 6, fallback: the repository name ends in `-NVFP4` or `-FP8`."""
    name = repo_id.rsplit("/", 1)[-1].strip().lower()
    for suffix, label in _REPO_NAME_SUFFIXES.items():
        if name.endswith(suffix):
            return [label]
    return []


def _quant_method_quantizations(config: dict[str, Any] | None) -> list[str]:
    """§4 row 7: `config.json` -> `quantization_config.quant_method`."""
    quantization = _quantization_config(config)
    if quantization is None:
        return []
    method = _string(quantization.get("quant_method"))
    if method is None:
        return []
    key = method.strip().lower()
    if key == "bitsandbytes":
        return [_bitsandbytes_label(quantization)]
    label = _QUANT_METHOD_LABELS.get(key)
    return [label] if label is not None else []


def _bitsandbytes_label(quantization: dict[str, Any]) -> str:
    """`bitsandbytes-<bits>bit` when the width is known, plain otherwise."""
    bits = _int(quantization.get("bits"))
    if bits is None and quantization.get("load_in_4bit") is True:
        bits = 4
    if bits is None and quantization.get("load_in_8bit") is True:
        bits = 8
    return f"bitsandbytes-{bits}bit" if bits is not None else "bitsandbytes"


def _mlx_quantizations(config: dict[str, Any] | None) -> list[str]:
    """§4 row 8: `config.json` -> `quantization.bits` (+ `group_size`)."""
    if config is None:
        return []
    quantization = config.get("quantization")
    if not isinstance(quantization, dict):
        return []
    bits = _int(quantization.get("bits"))
    return [f"mlx-{bits}bit"] if bits is not None else []


def _dtype_quantizations(config: dict[str, Any] | None) -> list[str]:
    """§4 row 9: the config's dtype field, under either of its two key names."""
    if config is None:
        return []
    labels: list[str] = []
    for key in ("torch_dtype", "dtype"):
        labels.extend(_dtype_labels(config.get(key)))
    return labels


def _card_dtype_quantizations(card: dict[str, Any]) -> list[str]:
    """§4 row 9: the parameter dtypes captured in the manifest's hub card."""
    safetensors = card.get("safetensors")
    if not isinstance(safetensors, dict):
        return []
    parameters = safetensors.get("parameters")
    if not isinstance(parameters, dict):
        return []
    labels: list[str] = []
    for dtype in parameters:
        if isinstance(dtype, str):
            labels.extend(_dtype_labels(dtype))
    return labels


def _runtimes(
    manifest: Manifest, read_file: ReadFile, config: dict[str, Any] | None, fmt: list[str]
) -> list[str]:
    """§4 rows 10-13: mlx, diffusers, transformers and the llama.cpp hint."""
    labels: list[str] = []
    library = manifest.hub.library_name
    normalized = library.strip().lower() if isinstance(library, str) and library else None
    if normalized == "mlx" or manifest.repo_id.startswith("mlx-community/"):
        labels.append("mlx")
    model_index = _json_object(_read(read_file, MODEL_INDEX_JSON))
    if model_index is not None or normalized == "diffusers":
        labels.append("diffusers")
    model_type = config.get("model_type") if config is not None else None
    if _string(model_type) is not None and "mlx" not in labels and "diffusers" not in labels:
        labels.append("transformers")
    if "gguf" in fmt:
        labels.append("llama.cpp")
    return labels


# -- untrusted-input plumbing ---------------------------------------------------


def _quantization_config(config: dict[str, Any] | None) -> dict[str, Any] | None:
    """`config.json`'s `quantization_config` when it is an object, else None."""
    if config is None:
        return None
    quantization = config.get("quantization_config")
    return quantization if isinstance(quantization, dict) else None


def _read(read_file: ReadFile, name: str) -> str | None:
    """What *read_file* says about *name*; a caller that raises gives us None.

    The caller owns the I/O and its contract is a string or None, but the
    classifier must degrade rather than raise (AGENTS.md rule 8), so a fault is
    taken as the file being absent.
    """
    try:
        text = read_file(name)
    except Exception:
        return None
    return text if isinstance(text, str) else None


def _json_object(text: str | None) -> dict[str, Any] | None:
    """*text* as a JSON object, or None: repository content is untrusted (rule 8).

    Anything that is not JSON, or is JSON but not an object, is a signal
    absent — the same rule the manifest reader applies.
    """
    if not isinstance(text, str):
        return None
    try:
        data = json.loads(text)
    except Exception:
        return None
    return data if isinstance(data, dict) else None


def _string(value: object) -> str | None:
    """*value* when it is a non-empty string, else None."""
    return value if isinstance(value, str) and value else None


def _int(value: object) -> int | None:
    """*value* when it is an integer (a bool is not an integer here), else None."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _dtype_labels(value: object) -> list[str]:
    """The table's labels for a dtype value, which may also be a list of them."""
    if isinstance(value, str):
        candidates: list[object] = [value]
    elif isinstance(value, list):
        candidates = value
    else:
        return []
    labels: list[str] = []
    for candidate in candidates:
        if isinstance(candidate, str):
            label = _DTYPE_LABELS.get(candidate.strip().lower())
            if label is not None:
                labels.append(label)
    return labels


def _finished(values: list[str]) -> list[str]:
    """One axis, sorted and deduplicated, with `unknown` when nothing matched."""
    return sorted(set(values)) if values else [UNKNOWN]
