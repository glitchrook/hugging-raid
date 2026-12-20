# Hugging Raid

A small Docker application for Unraid and plain Docker hosts that keeps an archival copy of Hugging Face models on local disk and shows what is archived in a compact web UI: name, laboratory, format, quantization, size on disk, pinned commit revision, upstream update status and per-file SHA-256. One container, one port, no database.

![Hugging Raid library view](docs/screenshot.png)

## What this app is

Hugging Raid is a **model library and archiver** built for self-hosted storage arrays. It searches the Hugging Face Hub, downloads whole repositories or selected files (such as specific GGUF quantizations), pins every archive to its resolved commit SHA, and records locally computed SHA-256 checksums for every file.

Key properties:

- **Real files only under `/models`.** Every archived repository lives at `/models/<owner>--<model-name>/` with upstream files byte-for-byte, no symlinks or hard links, and `hugging-raid.manifest.json` written atomically last as the completion marker.
- **Resumable, verified downloads.** Downloads use `huggingface_hub` with configurable parallel file workers, support pause/resume and automatic resume after a restart, and verify file integrity locally.
- **Spin-down friendly.** Routine library loads, detail views and background polling read a cache under `/config/details` and never touch the archive disks until container startup, a manual rescan, or an active job.
- **Upstream awareness and editable metadata.** Check one model or the whole library for newer upstream commits (manually or on a schedule), and override derived metadata or tags in `/config/edits` without modifying `/models`.
- **Download hours.** One window a day in which jobs download, in the container's time zone. Outside it, Start, Update and Resume wait as *Scheduled* and say when they begin; a job running when the window ends is *Suspended* and continues at the next one. **Start now** runs a scheduled job at once. Set it from the clock in the header.
- **Finished archives stay untouched.** Nothing alters a completed model directory unless you explicitly run Update or Delete.

**What it is not:** Hugging Raid does not run inference, convert weights or serve models over an API. Mount `/models` read-only into your inference or image-generation containers instead.

## Running on Docker

### Option 1: Run from the published image

Pre-built images are published to GitHub Container Registry at `ghcr.io/glitchrook/hugging-raid` (`:latest`, `:<12-char-sha>`, and version tags when released).

#### With Docker Compose

Copy `.env.example` to `.env`, uncomment `IMAGE=ghcr.io/glitchrook/hugging-raid:latest` (plus your paths, `PUID`/`PGID`, and optional `HF_TOKEN`), then pull and start:

```bash
cp .env.example .env
docker compose pull
docker compose up -d --no-build
```

#### With `docker run`

```bash
docker run -d \
  --name hugging-raid \
  --restart unless-stopped \
  -p 8080:8080 \
  -e PUID=1000 \
  -e PGID=1000 \
  -e UMASK=022 \
  -v /path/to/config:/config \
  -v /path/to/models:/models \
  ghcr.io/glitchrook/hugging-raid:latest
```

Add `-e HF_TOKEN=hf_...` only if you need to archive gated or private repositories.

### Option 2: Build and run locally with Docker Compose

From a clone of this repository, `docker compose up --build` works with no `.env` file:

```bash
docker compose up --build
```

The web UI answers on `http://localhost:8080` and stores data under `./.data/config` and `./.data/models`.

### Volumes and layout on disk

| Container path | Purpose |
|---|---|
| `/config` | Job state, read cache (`/config/details`), metadata overrides (`/config/edits`), upstream check records (`/config/updates`), the download hours (`/config/download-hours.json`), `HF_HOME` scratch (`/config/hf`) and unprivileged `HOME` (`/config/home`). Must be writable by `PUID:PGID` (the container exits with code `2` if it cannot write there). |
| `/models` | Archived repositories only, at `/models/<owner>--<model-name>/`. If `/models` is read-only or not writable by `PUID:PGID`, the container logs a warning and starts in read-only mode. |

### Configuration

| Variable | Default | Description |
|---|---|---|
| `PUID` | `1000` | UID the application runs as (`99` on Unraid). `0` is refused. |
| `PGID` | `1000` | GID the application runs as (`100` on Unraid). `0` is refused. |
| `UMASK` | `022` | Octal umask for created files (`022` -> `0644`/`0755`; `002` -> `0664`/`0775` for multi-user shares). |
| `HF_TOKEN` | *(empty)* | Optional Hugging Face token for gated or private repositories. Read from the environment only; redacted from logs, never returned by the API and never written to disk. |
| `TZ` | `Europe/Amsterdam` | Time zone name. The download hours are read in it, so `22:00` is ten at night where you are. Unraid does not pass its own time zone to a container. |
| `HFRAID_DOWNLOAD_WORKERS` | `4` | Number of files downloaded concurrently per job (minimum `1`). Adjust to suit your storage array. |
| `HFRAID_UPDATE_CHECK_HOURS` | `0` | Interval in hours for automatic upstream update checks across complete archives (`0` disables periodic checks). |
| `HFRAID_ACCESS_LOG` | `quiet` | `quiet` omits successful static-file requests and API polls; `full` logs every HTTP access line. |
| `HFRAID_LOG_LEVEL` | `INFO` | Application log level: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. |

Compose-only overrides in `.env` (see `.env.example`): `HFRAID_PORT` (default `8080`), `HFRAID_CONFIG_DIR` (`./.data/config`), `HFRAID_MODELS_DIR` (`./.data/models`) and `IMAGE` (`hugging-raid:dev`).

The container starts as root to apply best-effort ownership on `/config` (recursively) and the top directory of `/models`, drops to `PUID:PGID` with no supplementary groups, checks writability as that user, and `exec`s uvicorn as PID 1. To open a shell as `PUID:PGID`:

```bash
docker compose run --rm hugging-raid sh
```

### Download hours

Open the clock in the header to set the two times of day between which jobs may download. `22:00` to `04:00` crosses midnight; `07:00` to `12:00` does not. With the schedule off (or the two times equal) every hour is allowed.

- **Outside the hours**, Start, Update and Resume give the job the status `scheduled`. Its row says so, and offers **Start now** (run it at once, whatever the clock says) and **Pause**.
- **When the hours end**, a running job is made `suspended`. It keeps the files that arrived and begins again by itself when the window opens.
- **Paused** is yours alone: the clock never resumes a job you paused. Resume it by hand.
- The modal shows the zone the container uses and its current time. Update checks ignore the hours.

### Pointing another container at an archived model

Mount the host models directory **read-only** into any consumer container (such as vLLM, llama.cpp or ComfyUI) and pass the model directory path directly:

```bash
-v /path/to/models:/models:ro
```

For example, `Qwen/Qwen2.5-Coder-32B-Instruct` lives at `/models/Qwen--Qwen2.5-Coder-32B-Instruct`, and a GGUF file lives inside `/models/<owner>--<repo-name>/<file>.gguf`.

## Launching on Unraid

### Option 1: Using the Unraid template

The Unraid XML template is maintained in a separate repository: [glitchrook/unraid-templates](https://github.com/glitchrook/unraid-templates) (prepared for Unraid Community Applications).

To install directly from the template file before or outside Community Applications:

1. Download `templates/hugging-raid.xml` from `glitchrook/unraid-templates` into `/boot/config/plugins/dockerMan/templates-user/my-hugging-raid.xml` on the Unraid flash drive.
2. In the Unraid WebUI, open **Docker -> Add Container** and select **hugging-raid** from the **Template** dropdown.
3. Review the paths, port and optional `HF_TOKEN`, then click **Apply**.

### Option 2: Manual setup in the Unraid Docker UI

In **Docker -> Add Container**, fill in the fields below:

| Field | Value |
|---|---|
| **Name** | `hugging-raid` |
| **Repository** | `ghcr.io/glitchrook/hugging-raid:latest` |
| **Network Type** | `Bridge` |
| **WebUI** | `http://[IP]:[PORT:8080]/` |
| **Icon URL** | `https://raw.githubusercontent.com/glitchrook/hugging-raid/main/unraid/hugging-raid.png` |
| **Port** (`8080` -> `8080`, TCP) | Host port for the WebUI (`8080` or any free port) |
| **Path** (`/config`, Read/Write) | `/mnt/user/appdata/hugging-raid` |
| **Path** (`/models`, Read/Write) | `/mnt/user/models` *(or your preferred models share)* |
| **Variable** (`PUID`) | `99` |
| **Variable** (`PGID`) | `100` |
| **Variable** (`UMASK`) | `022` *(or `002` for multi-user SMB shares)* |
| **Variable** (`HF_TOKEN`) | *(optional, set Mask = Yes)* Hugging Face read token |

Optional advanced variables: `HFRAID_DOWNLOAD_WORKERS` (`4`), `HFRAID_UPDATE_CHECK_HOURS` (`0`), `HFRAID_ACCESS_LOG` (`quiet`), `HFRAID_LOG_LEVEL` (`INFO`).

### Unraid notes

- **Array spin-down:** Page loads and automatic polling read `/config/details` (on `appdata`/cache) and do not wake array disks. The `/models` share is only touched on container startup, when clicking the rescan button, or during an active archive, update, verify or delete operation.
- **Sharing models with other Unraid containers:** Add a read-only path mapping from `/mnt/user/models` to `/models` (`Read Only`) in any inference container and point it at `/models/<owner>--<model-name>`.
- **Log rotation:** Configure Docker log rotation globally in Unraid's Docker settings or add `--log-opt max-size=10m --log-opt max-file=3` to **Extra Parameters**.
- **Reinstalling safely:** Removing and recreating the container from the template preserves both `/mnt/user/appdata/hugging-raid` and `/mnt/user/models`.

## Development environment

### Prerequisites

- Python **3.12** or newer
- Node.js **22.13** or newer (or **24+**)
- GNU Make
- Docker (only required for image builds, `make test-image`, `make test-e2e` and `make lock`)

### Running locally

`make dev` creates `.venv` and installs frontend dependencies automatically, then runs the FastAPI backend with reload on `:8000` and the Vite dev server on `:5173`.

Because the backend defaults to `/models` and `/config` (and runs from `backend/`), pass absolute paths for local development outside Docker:

```bash
mkdir -p .data/models .data/config
HFRAID_MODELS_ROOT="$PWD/.data/models" \
HFRAID_CONFIG_DIR="$PWD/.data/config" \
HFRAID_HF_HOME="$PWD/.data/config/hf" \
make dev
```

Open `http://localhost:5173`. Vite proxies `/api` to `http://127.0.0.1:8000` without rewriting `Host`, so the backend's same-origin protection for mutating requests continues to work. Export `HF_TOKEN` in the same shell if you want to test gated or private Hugging Face repositories.

### Keeping the API client in sync

The frontend talks to the backend exclusively through a generated TypeScript client (`frontend/src/api/schema.d.ts`) built from `backend/openapi.json`. After changing any backend route or Pydantic payload, regenerate and verify both files:

```bash
make client
make client-check
```

## Running tests and checks

Run `make` with no arguments to list every target. CI runs the same commands.

| Command | What it runs |
|---|---|
| `make test` | All offline unit tests: backend (`pytest`, with a socket guard blocking off-machine network access) and frontend (`vitest`). |
| `make test-backend` | Backend unit tests only. Pass `PYTEST_ARGS="-k pattern"` to filter. |
| `make test-frontend` | Frontend unit tests only (Vitest + React Testing Library). |
| `make lint` | Backend `ruff check`, `ruff format --check`, strict `mypy`; frontend ESLint, Prettier check and TypeScript typecheck. |
| `make fmt` | Apply formatters and safe lint fixes across backend and frontend. |
| `make client-check` | Fail if `backend/openapi.json` or `frontend/src/api/schema.d.ts` differs from what is committed. |
| `HFRAID_INTEGRATION=1 make test-integration` | Opt-in integration tests against three tiny public Hub repositories (< 2 MB total). |
| `make test-image` | Builds `IMAGE` (`hugging-raid:dev` by default) and runs container checks (identity, umask, writability, logs, published port). Requires a local Docker daemon. |
| `make test-e2e` | Opt-in end-to-end suite deploying `IMAGE` with two named volumes and archiving the three tiny Hub repositories through the API. Requires Docker and network access. |
| `make build` | Build the production container image (`hugging-raid:dev`). |
| `make lock` | Regenerate `backend/requirements.txt` and `backend/requirements-dev.txt` inside the Linux Python base image. Requires Docker. |

## Development note

Hugging Raid is actively developed in a private repository and published to GitHub as squashed snapshots, so the public commit history is intentionally compact. Issues and pull requests on GitHub are welcome.

## Licence

MIT — see [`LICENSE`](LICENSE).
