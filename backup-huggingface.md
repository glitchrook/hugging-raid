# Backup Hugging Face Repositories

## 1\. Background: how Hugging Face stores things on your machine

When you do something like:

```py
from transformers import AutoModel, AutoTokenizer
model = AutoModel.from_pretrained("bert-base-uncased")
tokenizer = AutoTokenizer.from_pretrained("bert-base-uncased")
```

internally the libraries:

1. Download the files from the Hub (weights, config, tokenizer).  
2. Store them in a versioned cache directory on disk (by default something like `~/.cache/huggingface/hub`). ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache))  
3. Next time, load directly from that cache instead of re-downloading. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/quick-start))

The low-level download function `hf_hub_download()` explicitly says:

* It downloads a file,  
* Caches it,  
* Returns a path into the cache that must not be modified, otherwise the cache can be corrupted. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/download))

So:

* Cache \= shared internal storage, ephemeral, auto-managed.  
* Your model folders \= self-contained directories you create for long-term storage and backups.

Storing models “properly” means:

* Let the cache do its job.  
* Create explicit local model directories for anything important.  
* Store/backup those directories, not random cache internals.

---

## 2\. Decide where your local models live

Pick one root folder on a reliable disk, for example:

* Linux/macOS: `/home/you/models` or `/mnt/bigdisk/hf-models`  
* Windows: `D:\hf-models`

Inside this root you will have one subfolder per model, e.g.:

* `/home/you/models/bert-base-uncased`  
* `/home/you/models/meta-llama-3-8b`  
* `D:\hf-models\sdxl-base`

You will then:

* Download or export models into those subfolders.  
* Load models from those folders.  
* Backup those folders (zip/tar/copy).

---

## 3\. Method A (Python): load once, then save with `save_pretrained`

This is very simple and beginner-friendly.

### 3.1 Download and save

```py
from transformers import AutoModel, AutoTokenizer

model_id = "bert-base-uncased"
local_dir = "/home/you/models/bert-base-uncased"  # adjust path

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModel.from_pretrained(model_id)

tokenizer.save_pretrained(local_dir)
model.save_pretrained(local_dir)
```

What this does:

* `from_pretrained(model_id)` downloads into the cache (if not present yet). ([Hugging Face](https://huggingface.co/docs/transformers/en/models))  
* `save_pretrained(local_dir)` writes a complete copy into your chosen folder (config \+ weights \+ tokenizer files). ([Hugging Face](https://huggingface.co/docs/transformers/en/main_classes/model))

Now `/home/you/models/bert-base-uncased` is your stored local model.

### 3.2 Load from that folder later (offline-friendly)

```py
from transformers import AutoModel, AutoTokenizer

local_dir = "/home/you/models/bert-base-uncased"

tokenizer = AutoTokenizer.from_pretrained(local_dir)
model = AutoModel.from_pretrained(local_dir)

```

`from_pretrained` accepts either a model name (Hub) or a local directory path as long as that directory contains a valid `config.json` and the weight files. ([Hugging Face](https://huggingface.co/docs/transformers/en/main_classes/model))

This pattern is the official way to store models on disk and reload them.

---

## 4\. Method B (Python): use `snapshot_download` as a “repo snapshot”

If you want a directory that mirrors the entire Hub repo (including extra files like README, merges, Lora adapters, etc.), the Hub library has `snapshot_download()`.

### 4.1 Download a full repo into a folder

```py
from huggingface_hub import snapshot_download

repo_id = "bert-base-uncased"
local_dir = "/home/you/models/bert-base-uncased"

snapshot_download(
    repo_id=repo_id,
    local_dir=local_dir,
    local_dir_use_symlinks=False,  # important for portable storage
)
```

* `snapshot_download` pulls all files for that repo and revision, and caches them. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.18.0.rc0/en/guides/download))  
* `local_dir` tells it to also create a full working copy in your chosen folder. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.17.0.rc0/en/guides/download))  
* `local_dir_use_symlinks=False` forces real files instead of symlinks pointing into the cache; this is better for backups and moving to other machines. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.22.1/en/package_reference/file_download))

### 4.2 Load from that directory

```py
from transformers import AutoModel, AutoTokenizer

local_dir = "/home/you/models/bert-base-uncased"

tokenizer = AutoTokenizer.from_pretrained(local_dir)
model = AutoModel.from_pretrained(local_dir)
```

Same idea as in Method A: you always load from the directory, not from arbitrary cache paths.

---

## 5\. Method C (CLI): `hf download --local-dir`

If you prefer the command line, the `hf` CLI (from `huggingface_hub`) can download a model directly into your model store folder.

### 5.1 Install the CLI

```sh
pip install -U huggingface_hub
hf --help
```

The docs describe `hf download` as the recommended way to download files from the Hub via CLI, with an optional `--local-dir` for a git-like “working directory” workflow. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.34.0/en/guides/cli))

### 5.2 Download an entire model repo to a local dir

```sh
hf download meta-llama/Meta-Llama-3-8B-Instruct \
  --local-dir "/home/you/models/llama3-8b"

```

This:

* Downloads the whole repo.  
* Uses the cache system under the hood.  
* Creates `/home/you/models/llama3-8b` with the files plus a small internal `.cache/huggingface` subfolder for metadata. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.34.0/en/guides/cli))

Later in Python:

```py
from transformers import AutoModelForCausalLM, AutoTokenizer

model_dir = "/home/you/models/llama3-8b"
tokenizer = AutoTokenizer.from_pretrained(model_dir)
model = AutoModelForCausalLM.from_pretrained(model_dir)
```

Again: local directory → `from_pretrained(local_dir)`.

---

## 6\. How this relates to the cache (and when to move it)

### 6.1 Where the cache is by default

The Hub cache lives by default under `~/.cache/huggingface/hub` (or the OS-specific equivalent). ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache))

You can change its location by:

* Passing `cache_dir=` arguments to download/functions, or  
* Setting environment variables like `HF_HOME`, `HUGGINGFACE_HUB_CACHE`, or `TRANSFORMERS_CACHE` so the libraries use a different root. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache))

Changing `HF_HOME`, for example, moves where the Hub libraries keep both the token and the cache. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/package_reference/environment_variables))

### 6.2 Important rule: do not edit cache files

The low-level docs are explicit that `hf_hub_download` returns a path that is a pointer into this cache and you should not modify those files because you risk corrupting the cache. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/download))

So:

* Use the cache as built-in storage for “whatever you happen to download”.  
* Use your model store folders for anything you care about long term.

If the cache becomes messy or too large, the CLI provides commands like `hf cache info` and `hf cache delete/clear` to clean it up (and `hf cache verify` to check files against checksum). ([Hugging Face](https://huggingface.co/docs/huggingface_hub/main/en/guides/cli))

---

## 7\. Backing up and verifying local model folders

Once you have a folder per model under your chosen root, you can treat them like any other assets:

1. Backup strategy

   * Zip or `tar.gz` each model directory.  
   * Store it on a reliable filesystem (ext4, NTFS, APFS, exFAT, etc.; avoid FAT32 for multi-GB files because of the 4 GB limit).  
   * Copy to external drives, NAS, etc., as you would with large project/data folders.  
2. Verification

   * Use `hf cache verify` if you want to check a cache snapshot or local directory against the Hub checksums:

```sh
hf cache verify deepseek-ai/DeepSeek-OCR
```

   *  or point it at a local directory. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/main/en/guides/cli))  
   * Or generate your own hashes (`sha256sum` or similar) for archives.

3. Restoration

   * Unzip/untar the folder into your model root.  
   * Load with `from_pretrained("/path/to/restored/folder")`.

No interaction with the cache is strictly required for restore, as long as the folder is complete.

---

## 8\. Quick, concrete recipes

### 8.1 Minimal Python-only recipe (beginner-friendly)

1. Choose root: `/home/you/models`  
2. Download \+ save:

```py
from transformers import AutoModel, AutoTokenizer

model_id = "bert-base-uncased"
local_dir = "/home/you/models/bert-base-uncased"

tokenizer = AutoTokenizer.from_pretrained(model_id)
model = AutoModel.from_pretrained(model_id)

tokenizer.save_pretrained(local_dir)
model.save_pretrained(local_dir)
```

3. Later, load from disk:

```py
from transformers import AutoModel, AutoTokenizer

model_dir = "/home/you/models/bert-base-uncased"
tokenizer = AutoTokenizer.from_pretrained(model_dir)
model = AutoModel.from_pretrained(model_dir)
```

### 8.2 Minimal CLI \+ Python recipe

1. Download via CLI:


```sh
hf download sentence-transformers/all-MiniLM-L6-v2 \
  --local-dir "/home/you/models/all-MiniLM-L6-v2"
```

2. Use in Python:

```py
from sentence_transformers import SentenceTransformer

model_dir = "/home/you/models/all-MiniLM-L6-v2"
model = SentenceTransformer(model_dir)
```

(For plain Transformers models you would use `AutoModel` / `AutoTokenizer`, same as above.)

---

## Short bullet summary

* Hugging Face models are stored in a cache by default (`~/.cache/huggingface/hub`), managed by Hub libraries and configurable via environment variables like `HF_HOME` and `TRANSFORMERS_CACHE`. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/manage-cache))

* Cache paths returned by `hf_hub_download` are pointers to that cache and must not be edited directly. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/en/guides/download))

* To “store models locally properly”, create your own model store root directory, and for each model:

  * Use `save_pretrained()` after `from_pretrained`, or ([Hugging Face](https://huggingface.co/docs/transformers/en/main_classes/model))  
  * Use `snapshot_download(repo_id, local_dir=..., local_dir_use_symlinks=False)`, or ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.18.0.rc0/en/guides/download))  
  * Use `hf download <repo> --local-dir <folder>` from the CLI. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/v0.34.0/en/guides/cli))  
* Always load offline with `from_pretrained("/path/to/folder")`, not with random cache paths. ([Hugging Face](https://huggingface.co/docs/transformers/en/main_classes/model))

* Back up these model folders (zip/tar, copy) just like any other large project directory, and optionally verify them using hashes or `hf cache verify`. ([Hugging Face](https://huggingface.co/docs/huggingface_hub/main/en/guides/cli))

