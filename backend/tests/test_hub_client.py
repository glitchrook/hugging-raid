"""`RealHubClient` against a scripted Hub: no network, real library types.

The api object is injected as a fake with the same method surface
(`_HfApiLike` in the module under test); success payloads come from recorded
Hub responses under ``tests/fixtures/hub/``, replayed through the library's
own ``ModelInfo`` so the mapping is tested against the real dataclass. Error
paths raise the library's own exceptions, built on real ``httpx2`` responses,
and must come out as the contract's error family with the retry flags the job
worker's backoff depends on.
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

import httpx2
import pytest
from huggingface_hub.errors import (
    GatedRepoError,
    HfHubHTTPError,
    LocalEntryNotFoundError,
    OfflineModeIsEnabled,
    RepositoryNotFoundError,
    RevisionNotFoundError,
)
from huggingface_hub.hf_api import ModelInfo

from hugging_raid.archive.manifest import ArchivedFile, Manifest, ToolBlock, UpstreamFile
from hugging_raid.classify import classify
from hugging_raid.hub.client import RealHubClient, _progress_class
from hugging_raid.hub.contract import (
    AccessDenied,
    HubCard,
    HubError,
    HubModelDetails,
    HubSafetensors,
    HubSearchResult,
    HubServerError,
    HubUnreachable,
    HubUpstream,
    NetworkError,
    RateLimited,
    RepoNotFound,
    RepositoryGone,
)

FIXTURES = Path(__file__).parent / "fixtures" / "hub"
REPO_ID = "qwen/qwen2.5-0.5b-instruct"
SHA = "7ae557604adf67be50417f59c2c2f167def9a775"
LIGHT_REPO_ID = "hf-internal-testing/tiny-random-bert-safetensors"
LIGHT_SHA = "bd292ab7ea2501a25911efc4bbc2408792a6152d"


def _recorded(fixture: str) -> ModelInfo:
    """A recorded Hub response, replayed through the library's own class."""
    data = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    # The dataclass ships py.typed but its ``**kwargs`` constructor is
    # untyped; the call goes through Any on purpose.
    build: Any = ModelInfo
    return cast(ModelInfo, build(**data))


def _recorded_search(fixture: str) -> list[Any]:
    """A recorded Hub search answer, replayed through the library's class."""
    data = json.loads((FIXTURES / fixture).read_text(encoding="utf-8"))
    # The dataclass's ``**kwargs`` constructor is untyped; the call goes
    # through Any on purpose.
    build: Any = ModelInfo
    return [build(**item) for item in data]


def _response(status_code: int) -> httpx2.Response:
    """A real response object for the library's HTTP errors to carry."""
    request = httpx2.Request("GET", f"https://huggingface.co/api/models/{REPO_ID}")
    return httpx2.Response(status_code, request=request)


class FakeApi:
    """The scripted Hub: one describe outcome, one download outcome."""

    def __init__(
        self,
        *,
        info: ModelInfo | None = None,
        describe_error: BaseException | None = None,
        download_error: BaseException | None = None,
        search_error: BaseException | None = None,
        search_results: list[Any] | None = None,
        file_bytes: bytes = b"model-bytes",
    ) -> None:
        self.info = info
        self.describe_error = describe_error
        self.download_error = download_error
        self.search_error = search_error
        self.search_results = (
            list(search_results)
            if search_results is not None
            else _recorded_search("search_results.json")
        )
        self.file_bytes = file_bytes
        self.calls: list[dict[str, Any]] = []

    def model_info(
        self,
        repo_id: str,
        *,
        revision: str | None = None,
        files_metadata: bool = False,
        token: bool | str | None = None,
    ) -> ModelInfo:
        self.calls.append(
            {
                "call": "model_info",
                "repo_id": repo_id,
                "revision": revision,
                "files_metadata": files_metadata,
                "token": token,
            }
        )
        if self.describe_error is not None:
            raise self.describe_error
        assert self.info is not None, "script a describe outcome"
        return self.info

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        revision: str | None = None,
        local_dir: str | Path | None = None,
        tqdm_class: type[Any] | None = None,
        token: bool | str | None = None,
    ) -> str:
        self.calls.append(
            {
                "call": "hf_hub_download",
                "repo_id": repo_id,
                "filename": filename,
                "revision": revision,
                "local_dir": local_dir,
                "tqdm_class": tqdm_class,
                "token": token,
            }
        )
        if self.download_error is not None:
            raise self.download_error
        assert local_dir is not None and tqdm_class is not None
        destination = Path(local_dir) / filename
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(self.file_bytes)
        # Drive the bar the way the installed library does (file_download.py:
        # plain instantiation, context manager, one update per chunk).
        bar = tqdm_class(desc=filename, total=len(self.file_bytes), unit="B", unit_scale=True)
        with bar:
            bar.update(len(self.file_bytes))
        return str(destination)

    def list_models(
        self,
        *,
        search: str | None = None,
        limit: int | None = None,
        expand: list[str] | None = None,
    ) -> list[Any]:
        self.calls.append(
            {"call": "list_models", "search": search, "limit": limit, "expand": expand}
        )
        if self.search_error is not None:
            raise self.search_error
        return self.search_results


def _client(fake: FakeApi, tmp_path: Path) -> RealHubClient:
    return RealHubClient(tmp_path / "hf", api_factory=lambda: fake)


class TestDescribe:
    def test_a_recorded_rich_response_maps_whole(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_rich.json"))
        result = _client(fake, tmp_path).describe(REPO_ID)
        assert result.repo_id == REPO_ID
        assert result.requested_revision == "main"
        assert result.sha == SHA
        assert len(result.files) == 5
        first = result.files[0]
        assert first.path == ".gitattributes"
        assert first.size > 0
        assert result.hub.license == "apache-2.0"
        assert result.details.card == HubCard(
            license=["apache-2.0"],
            languages=["en"],
            base_model=["Qwen/Qwen2.5-0.5B"],
        )
        assert result.hub.pipeline_tag == "text-generation"
        assert result.hub.library_name == "transformers"
        assert "safetensors" in result.hub.tags
        assert result.hub.gated is False
        # The fixture's safetensors block, keyed by dtype as §4 row 9 needs it.
        assert result.hub.card == {"safetensors": {"parameters": {"BF16": 494032768}}}

    def test_a_recorded_minimal_response_maps_with_none_fields(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_minimal.json"))
        result = _client(fake, tmp_path).describe(REPO_ID)
        assert result.hub.license is None
        assert result.hub.pipeline_tag is None
        assert result.hub.gated is False
        assert len(result.files) == 3

    def test_a_recorded_gated_response_normalises_to_true(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_gated.json"))
        result = _client(fake, tmp_path).describe("meta-llama/llama-3.1-8b-instruct")
        # The Hub says "manual"; any gating is gated for us.
        assert result.hub.gated is True
        assert result.hub.license == "llama3.1"
        assert result.hub.card == {"safetensors": {"parameters": {"BF16": 8030261248}}}

    def test_card_string_and_list_shapes_become_one_details_object(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_card_list.json"))
        result = _client(fake, tmp_path).describe("org/card-list-model")

        assert result.details == HubModelDetails(
            author="hf-internal-testing",
            created_at="2022-09-29T15:22:34.000Z",
            last_modified="2022-09-29T15:23:23.000Z",
            downloads=14686,
            likes=0,
            trending_score=12.0,
            pipeline_tag=None,
            library_name="transformers",
            tags=["transformers", "safetensors", "bert", "endpoints_compatible", "region:us"],
            card=HubCard(
                license=["apache-2.0", "mit"],
                languages=["en"],
                datasets=["org/training-data", "org/other-data"],
                base_model=["Qwen/Qwen2.5-0.5B", "meta-llama/Meta-Llama-3.1-8B"],
            ),
            safetensors=HubSafetensors(total=127975, parameters={"F32": 127463, "BF16": 512}),
        )

    def test_a_gguf_like_answer_has_no_card_and_no_safetensors(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_gguf.json"))
        result = _client(fake, tmp_path).describe("org/gguf-model")

        assert result.details.card is None
        assert result.details.safetensors is None
        assert result.details.tags == ["gguf", "text-generation"]
        assert [file.path for file in result.files] == [
            ".gitattributes",
            "README.md",
            "model.Q4_K_M.gguf",
        ]

    def test_language_and_languages_both_feed_one_list(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_card_list.json")
        scripted: Any = info
        scripted.card_data = {"language": "en", "languages": ["fr", "de"]}

        result = _client(FakeApi(info=info), tmp_path).describe("org/card-list-model")

        assert result.details.card is not None
        assert result.details.card.languages == ["en", "fr", "de"]

    def test_malformed_descriptive_fields_degrade_instead_of_failing(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_card_list.json")
        scripted: Any = info
        scripted.author = 7
        scripted.created_at = object()
        scripted.last_modified = 7
        scripted.downloads = "many"
        scripted.likes = True
        scripted.trending_score = "hot"
        scripted.tags = ["fine", 7, "", None]
        scripted.card_data = {"license": 7, "language": 7, "datasets": 7, "base_model": 7}
        scripted.safetensors = {"parameters": {"F32": "many", 7: 2}, "total": "many"}

        result = _client(FakeApi(info=info), tmp_path).describe("org/card-list-model")

        assert result.details == HubModelDetails(
            tags=["fine"],
            library_name="transformers",
            card=HubCard(),
            safetensors=None,
        )

    def test_an_absent_safetensors_block_leaves_the_card_empty(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        info.safetensors = None  # a repository without the safetensors summary
        result = _client(FakeApi(info=info), tmp_path).describe(REPO_ID)
        assert result.hub.card == {}

    @pytest.mark.parametrize(
        ("safetensors", "why"),
        [
            ({"parameters": "not a dict", "total": 1}, "parameters is not a dict"),
            ({"parameters": {}, "total": 0}, "parameters is empty"),
            ({"total": 1}, "parameters is absent altogether"),
        ],
    )
    def test_a_safetensors_block_without_usable_parameters_degrades_to_an_empty_card(
        self, tmp_path: Path, safetensors: Any, why: str
    ) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        # The raw-dict shapes go through Any on purpose, the way _recorded
        # builds the dataclass itself: the dataclass declares its own type.
        scripted: Any = info
        scripted.safetensors = safetensors
        result = _client(FakeApi(info=info), tmp_path).describe(REPO_ID)
        assert result.hub.card == {}, why

    def test_junk_entries_in_parameters_are_dropped_not_fatal(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        scripted: Any = info
        scripted.safetensors = {"parameters": {"F32": 5, "junk": "x", 7: 2, "odd": True}}
        result = _client(FakeApi(info=info), tmp_path).describe(REPO_ID)
        # Only dtype/count pairs survive: the classifier reads str -> int, and
        # an odd Hub response must never stop the manifest from being written.
        assert result.hub.card == {"safetensors": {"parameters": {"F32": 5}}}

    def test_a_plain_dict_safetensors_block_maps_too(self, tmp_path: Path) -> None:
        # SafeTensorsInfo is a dict subclass; a raw dict shape maps the same way.
        info = _recorded("model_info_blobs_minimal.json")
        scripted: Any = info
        scripted.safetensors = {"parameters": {"F16": 10}, "total": 10}
        result = _client(FakeApi(info=info), tmp_path).describe(REPO_ID)
        assert result.hub.card == {"safetensors": {"parameters": {"F16": 10}}}

    def test_one_call_with_files_metadata_and_no_token(self, tmp_path: Path) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_minimal.json"))
        _client(fake, tmp_path).describe(REPO_ID, revision="v1")
        (call,) = fake.calls
        assert call["files_metadata"] is True
        assert call["revision"] == "v1"
        assert call["token"] is None  # D12: the library resolves the token itself

    def test_an_lfs_file_carries_the_sha256_the_hub_states(self, tmp_path: Path) -> None:
        result = _client(
            FakeApi(info=_recorded("model_info_blobs_minimal.json")), tmp_path
        ).describe(REPO_ID)

        by_path = {file.path: file for file in result.files}
        # The recorded pointer's own hash, as the Hub states it.
        assert by_path["model.safetensors"].sha256 == (
            "e5486a0800a79d1d3031517082e7f6d6852a0f449bcbc5c3ea7b897b0046976f"
        )
        # A plain Git blob has none, and none is invented for it (D4).
        assert by_path["config.json"].sha256 is None
        assert by_path[".gitattributes"].sha256 is None

    def test_an_ill_formed_lfs_hash_degrades_to_none(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        assert info.siblings is not None
        pointer = info.siblings[2].lfs
        assert pointer is not None

        pointer.sha256 = "sha256:not-a-hash"
        malformed = _client(FakeApi(info=info), tmp_path).describe(REPO_ID).files[2]
        assert malformed.path == "model.safetensors"
        assert malformed.size == 524633
        assert malformed.sha256 is None

        # The LFS block itself in an odd shape: the file still lists, whole.
        cast(Any, info.siblings[2]).lfs = "garbage"
        odd = _client(FakeApi(info=info), tmp_path).describe(REPO_ID).files[2]
        assert odd.sha256 is None
        assert odd.size == 524633

    def test_a_sha_that_is_not_a_commit_is_refused(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        info.sha = "main"  # a branch name must never leak into the pinned revision
        with pytest.raises(HubError, match="commit sha") as caught:
            _client(FakeApi(info=info), tmp_path).describe(REPO_ID)
        assert caught.value.retryable is False

    def test_a_file_without_a_size_is_refused(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        assert info.siblings is not None
        info.siblings[1].size = None
        with pytest.raises(HubError, match="did not report a size"):
            _client(FakeApi(info=info), tmp_path).describe(REPO_ID)

    def test_no_file_list_at_all_is_refused(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        info.siblings = None
        with pytest.raises(HubError, match="listed no files"):
            _client(FakeApi(info=info), tmp_path).describe(REPO_ID)

    def test_an_unusable_repo_id_raises_invalid_repo_id(self, tmp_path: Path) -> None:
        from hugging_raid.archive.paths import InvalidRepoId

        with pytest.raises(InvalidRepoId):
            _client(FakeApi(info=_recorded("model_info_blobs_minimal.json")), tmp_path).describe(
                "no-slash"
            )


class TestDescribeErrors:
    @pytest.mark.parametrize(
        ("error", "kind", "status", "retryable"),
        [
            (
                RepositoryNotFoundError("404", response=_response(404)),
                RepoNotFound,
                404,
                False,
            ),
            (
                RepositoryNotFoundError("401", response=_response(401)),
                AccessDenied,
                401,
                False,
            ),
            (
                GatedRepoError("403", response=_response(403)),
                AccessDenied,
                403,
                False,
            ),
            (
                RevisionNotFoundError("404", response=_response(404)),
                RepoNotFound,
                404,
                False,
            ),
            (
                HfHubHTTPError("429", response=_response(429)),
                RateLimited,
                429,
                True,
            ),
            (
                HfHubHTTPError("500", response=_response(500)),
                HubServerError,
                500,
                True,
            ),
            (
                HfHubHTTPError("503", response=_response(503)),
                HubServerError,
                503,
                True,
            ),
            (httpx2.ConnectError("no route"), NetworkError, None, True),
            (httpx2.TimeoutException("timed out"), NetworkError, None, True),
            (OfflineModeIsEnabled("offline"), NetworkError, None, True),
        ],
    )
    def test_the_contract_family_comes_out_with_its_flags(
        self,
        tmp_path: Path,
        error: BaseException,
        kind: type[HubError],
        status: int | None,
        retryable: bool,
    ) -> None:
        with pytest.raises(kind) as caught:
            _client(FakeApi(describe_error=error), tmp_path).describe(REPO_ID, revision="v1")
        assert type(caught.value) is kind
        assert caught.value.status_code == status
        assert caught.value.retryable is retryable

    def test_not_found_names_the_repository_and_the_revision(self, tmp_path: Path) -> None:
        error = RepositoryNotFoundError("404", response=_response(404))
        with pytest.raises(RepoNotFound) as caught:
            _client(FakeApi(describe_error=error), tmp_path).describe(REPO_ID, revision="v2")
        assert REPO_ID in str(caught.value)
        assert "v2" in str(caught.value)

    def test_gated_access_denied_says_it_is_gated(self, tmp_path: Path) -> None:
        error = GatedRepoError("403", response=_response(403))
        with pytest.raises(AccessDenied, match="gated"):
            _client(FakeApi(describe_error=error), tmp_path).describe(REPO_ID)

    def test_a_401_says_what_to_do_about_the_token(self, tmp_path: Path) -> None:
        error = RepositoryNotFoundError("401", response=_response(401))
        with pytest.raises(AccessDenied, match="token"):
            _client(FakeApi(describe_error=error), tmp_path).describe(REPO_ID)

    def test_an_unmapped_error_is_not_disguised(self, tmp_path: Path) -> None:
        with pytest.raises(ZeroDivisionError):
            _client(FakeApi(describe_error=ZeroDivisionError("a bug")), tmp_path).describe(REPO_ID)


class TestUpstream:
    """The update check's own call: light, and narrowed to three failures."""

    def test_one_light_call_with_no_files_metadata_no_expand_and_no_token(
        self, tmp_path: Path
    ) -> None:
        fake = FakeApi(info=_recorded("model_info_light.json"))
        _client(fake, tmp_path).upstream_of(LIGHT_REPO_ID, "main")
        (call,) = fake.calls
        assert call["repo_id"] == LIGHT_REPO_ID
        assert call["revision"] == "main"
        assert call["files_metadata"] is False  # the lightest call (2.4.0)
        assert call["token"] is None  # D12: the library resolves the token itself

    def test_a_recorded_light_answer_maps_whole(self, tmp_path: Path) -> None:
        info = _recorded("model_info_light.json")
        upstream = _client(FakeApi(info=info), tmp_path).upstream_of(LIGHT_REPO_ID, "main")

        assert upstream == HubUpstream(
            revision=LIGHT_SHA,
            downloads=14216,
            likes=0,
            created_at="2022-09-29T15:22:34.000Z",
            last_modified="2022-09-29T15:23:23.000Z",
        )

    def test_malformed_facts_degrade_instead_of_failing(self, tmp_path: Path) -> None:
        info = _recorded("model_info_light.json")
        scripted: Any = info
        scripted.downloads = "many"
        scripted.likes = True
        scripted.created_at = 42
        # A string in place of the parsed datetime passes through unchanged.
        scripted.last_modified = "not a timestamp"
        upstream = _client(FakeApi(info=info), tmp_path).upstream_of(LIGHT_REPO_ID, "main")
        assert upstream.revision == LIGHT_SHA
        assert upstream.downloads is None
        assert upstream.likes is None
        assert upstream.created_at is None
        assert upstream.last_modified == "not a timestamp"

    def test_a_sha_that_is_not_a_commit_is_refused(self, tmp_path: Path) -> None:
        info = _recorded("model_info_light.json")
        info.sha = "main"
        with pytest.raises(HubError, match="commit sha") as caught:
            _client(FakeApi(info=info), tmp_path).upstream_of(LIGHT_REPO_ID, "main")
        assert caught.value.retryable is False

    def test_an_unusable_repo_id_raises_invalid_repo_id(self, tmp_path: Path) -> None:
        from hugging_raid.archive.paths import InvalidRepoId

        with pytest.raises(InvalidRepoId):
            _client(FakeApi(info=_recorded("model_info_light.json")), tmp_path).upstream_of(
                "no-slash", "main"
            )


class TestUpstreamErrors:
    @pytest.mark.parametrize(
        ("error", "kind", "status", "retryable"),
        [
            (
                RepositoryNotFoundError("404", response=_response(404)),
                RepositoryGone,
                404,
                False,
            ),
            (
                # The library raises this class for a private repository too.
                RepositoryNotFoundError("401", response=_response(401)),
                RepositoryGone,
                401,
                False,
            ),
            (
                RevisionNotFoundError("404", response=_response(404)),
                RepositoryGone,
                404,
                False,
            ),
            (
                HfHubHTTPError("404", response=_response(404)),
                RepositoryGone,
                404,
                False,
            ),
            (
                HfHubHTTPError("429", response=_response(429)),
                RateLimited,
                429,
                True,
            ),
            (httpx2.ConnectError("no route"), HubUnreachable, None, True),
            (httpx2.TimeoutException("timed out"), HubUnreachable, None, True),
            (OfflineModeIsEnabled("offline"), HubUnreachable, None, True),
            (
                HfHubHTTPError("503", response=_response(503)),
                HubUnreachable,
                None,
                True,
            ),
            (
                # GatedRepoError is a RepositoryNotFoundError subclass (2.4.0),
                # but the repository exists: the check keeps the previous answer.
                GatedRepoError("403", response=_response(403)),
                HubUnreachable,
                None,
                True,
            ),
        ],
    )
    def test_the_check_family_comes_out_with_its_flags(
        self,
        tmp_path: Path,
        error: BaseException,
        kind: type[HubError],
        status: int | None,
        retryable: bool,
    ) -> None:
        with pytest.raises(kind) as caught:
            _client(FakeApi(describe_error=error), tmp_path).upstream_of(REPO_ID, "main")
        assert type(caught.value) is kind
        assert caught.value.status_code == status
        assert caught.value.retryable is retryable

    def test_a_429_wrapped_in_local_entry_not_found_stays_rate_limited(
        self, tmp_path: Path
    ) -> None:
        wrapped = LocalEntryNotFoundError("An error happened while trying to locate the file.")
        wrapped.__cause__ = HfHubHTTPError("429", response=_response(429))
        with pytest.raises(RateLimited) as caught:
            _client(FakeApi(describe_error=wrapped), tmp_path).upstream_of(REPO_ID, "main")
        assert caught.value.status_code == 429

    def test_an_unmapped_error_is_not_disguised(self, tmp_path: Path) -> None:
        with pytest.raises(ZeroDivisionError):
            _client(FakeApi(describe_error=ZeroDivisionError("a bug")), tmp_path).upstream_of(
                REPO_ID, "main"
            )


class TestSearch:
    def test_one_call_with_search_limit_and_the_expand_list(self, tmp_path: Path) -> None:
        fake = FakeApi()
        results = _client(fake, tmp_path).search("qwen", 5)

        (call,) = fake.calls
        assert call == {
            "call": "list_models",
            "search": "qwen",
            "limit": 5,
            "expand": [
                "pipeline_tag",
                "library_name",
                "downloads",
                "likes",
                "gated",
                "lastModified",
                "createdAt",
                "tags",
                "safetensors",
            ],
        }
        assert results == [
            HubSearchResult(
                repo_id="org/model",
                pipeline_tag="text-generation",
                library_name="transformers",
                downloads=1234,
                likes=56,
                gated="manual",
                last_modified="2024-09-25T17:00:57.000Z",
                created_at="2024-08-14T09:15:30.000Z",
                tags=[
                    "transformers",
                    "safetensors",
                    "llama",
                    "text-generation",
                    "pytorch",
                    "conversational",
                    "en",
                ],
                parameter_count=8030211248,
            ),
            HubSearchResult(repo_id="org/other", pipeline_tag=None, library_name=None),
        ]

    @pytest.mark.parametrize("gated", ["auto", "manual", False, None])
    def test_every_gating_answer_is_mapped_or_dropped(self, tmp_path: Path, gated: Any) -> None:
        build: Any = ModelInfo
        info = build(id="org/model", gated=gated)

        result = _client(FakeApi(search_results=[info]), tmp_path).search("qwen", 5)[0]

        assert result.gated == (gated if gated in ("auto", "manual") else None)

    def test_malformed_search_metadata_degrades_instead_of_failing(self, tmp_path: Path) -> None:
        build: Any = ModelInfo
        info = build(
            id="org/model",
            gated="unexpected",
            lastModified="2024-09-25T17:00:57.000Z",
            createdAt="2024-08-14T09:15:30.000Z",
            tags=["", 7, "llama", None],
            safetensors={"parameters": {"BF16": 1}, "total": "not an integer"},
        )

        result = _client(FakeApi(search_results=[info]), tmp_path).search("qwen", 5)[0]

        assert result.gated is None
        assert result.last_modified == "2024-09-25T17:00:57.000Z"
        assert result.created_at == "2024-08-14T09:15:30.000Z"
        assert result.tags == ["llama"]
        assert result.parameter_count is None

    def test_a_repository_without_safetensors_has_no_parameter_count(self, tmp_path: Path) -> None:
        build: Any = ModelInfo
        info = build(id="org/gguf", safetensors=None)

        result = _client(FakeApi(search_results=[info]), tmp_path).search("qwen", 5)[0]

        assert result.parameter_count is None

    def test_a_model_without_an_id_is_refused(self, tmp_path: Path) -> None:
        fake = FakeApi()
        build: Any = ModelInfo
        info = build(id="org/model")
        del info.id  # the load-bearing field: the Hub answer without it is unusable
        fake.list_models = lambda **kwargs: [info]  # type: ignore[method-assign]
        with pytest.raises(HubError, match="without an id"):
            _client(fake, tmp_path).search("qwen", 5)

    def test_a_blank_query_is_refused_before_any_call(self, tmp_path: Path) -> None:
        fake = FakeApi()
        with pytest.raises(HubError, match="query is required"):
            _client(fake, tmp_path).search("   ", 5)
        assert fake.calls == []

    def test_a_limit_below_one_is_refused_before_any_call(self, tmp_path: Path) -> None:
        fake = FakeApi()
        with pytest.raises(HubError, match="limit"):
            _client(fake, tmp_path).search("qwen", 0)
        assert fake.calls == []

    def test_errors_translate_through_the_same_family(self, tmp_path: Path) -> None:
        with pytest.raises(RateLimited) as caught:
            _client(
                FakeApi(search_error=HfHubHTTPError("429", response=_response(429))), tmp_path
            ).search("qwen", 5)
        assert caught.value.status_code == 429
        assert caught.value.retryable is True


class TestDownload:
    def test_one_call_at_the_pinned_sha_into_the_local_dir(self, tmp_path: Path) -> None:
        fake = FakeApi(file_bytes=b"0123456789")
        local_dir = tmp_path / "org--model"
        returned = _client(fake, tmp_path).download(REPO_ID, SHA, "model.bin", local_dir)
        (call,) = fake.calls
        assert call["revision"] == SHA
        assert call["local_dir"] == local_dir
        assert call["tqdm_class"] is not None
        assert call["token"] is None  # never passed: the library resolves it (D12)
        assert returned == local_dir / "model.bin"
        assert returned.read_bytes() == b"0123456789"

    def test_progress_sees_the_bytes_and_the_total(self, tmp_path: Path) -> None:
        deltas: list[tuple[int, int]] = []

        def on_progress(delta: int, total: int) -> None:
            deltas.append((delta, total))

        fake = FakeApi(file_bytes=b"x" * 32)
        _client(fake, tmp_path).download(REPO_ID, SHA, "model.bin", tmp_path / "d", on_progress)
        assert deltas == [(32, 32)]

    def test_an_exception_from_the_callback_aborts_and_is_not_wrapped(self, tmp_path: Path) -> None:
        class CancelJob(Exception):
            pass

        def on_progress(delta: int, total: int) -> None:
            raise CancelJob

        fake = FakeApi()
        # The fake drives the bar as the library does, so the callback's
        # exception escapes the download exactly as it escapes the real one.
        with pytest.raises(CancelJob):
            _client(fake, tmp_path).download(REPO_ID, SHA, "model.bin", tmp_path / "d", on_progress)

    def test_a_revision_that_is_not_a_sha_is_refused_before_any_call(self, tmp_path: Path) -> None:
        fake = FakeApi()
        with pytest.raises(HubError, match="full commit sha"):
            _client(fake, tmp_path).download(REPO_ID, "main", "model.bin", tmp_path / "d")
        assert fake.calls == []

    def test_a_429_wrapped_in_local_entry_not_found_stays_retryable(self, tmp_path: Path) -> None:
        wrapped = LocalEntryNotFoundError("An error happened while trying to locate the file.")
        wrapped.__cause__ = HfHubHTTPError("429", response=_response(429))
        with pytest.raises(RateLimited) as caught:
            _client(FakeApi(download_error=wrapped), tmp_path).download(
                REPO_ID, SHA, "model.bin", tmp_path / "d"
            )
        assert caught.value.status_code == 429
        assert caught.value.retryable is True

    def test_a_network_cause_inside_local_entry_not_found_maps_to_network(
        self, tmp_path: Path
    ) -> None:
        wrapped = LocalEntryNotFoundError("An error happened while trying to locate the file.")
        wrapped.__cause__ = httpx2.ConnectError("no route")
        with pytest.raises(NetworkError):
            _client(FakeApi(download_error=wrapped), tmp_path).download(
                REPO_ID, SHA, "model.bin", tmp_path / "d"
            )

    def test_a_consistency_oserror_is_a_local_failure_not_a_hub_one(self, tmp_path: Path) -> None:
        error = OSError("Consistency check failed: file should be of size 10 but has size 5")
        with pytest.raises(HubError) as caught:
            _client(FakeApi(download_error=error), tmp_path).download(
                REPO_ID, SHA, "model.bin", tmp_path / "d"
            )
        assert type(caught.value) is HubError
        assert caught.value.retryable is False

    def test_gated_download_maps_like_describe(self, tmp_path: Path) -> None:
        error = GatedRepoError("403", response=_response(403))
        with pytest.raises(AccessDenied, match="gated") as caught:
            _client(FakeApi(download_error=error), tmp_path).download(
                REPO_ID, SHA, "model.bin", tmp_path / "d"
            )
        assert caught.value.status_code == 403


class TestProgressBridge:
    """The mimic class, against the call patterns read in the installed 2.4.0 source."""

    def test_it_takes_the_kwargs_both_library_paths_pass(self) -> None:
        bridge = _progress_class(lambda delta, total: None)
        # http_get (file_download.py) instantiates with these...
        bar = bridge(desc="model.bin", total=10, initial=0, unit="B", unit_scale=True)
        # ...and the Xet reporter (utils/_xet_progress_reporting.py) with these.
        xet_bar = bridge(
            desc="reconstructing", total=10, unit="B", unit_scale=True, position=1, leave=True
        )
        assert (bar.total, bar.n) == (10, 0)
        assert (xet_bar.total, xet_bar.n) == (10, 0)

    def test_update_forwards_deltas_including_negative_ones(self) -> None:
        seen: list[tuple[int, int]] = []
        bridge = _progress_class(lambda delta, total: seen.append((delta, total)))
        bar = bridge(total=100)
        with bar:
            bar.update(40)
            bar.update(-10)  # a retry rewound a Range request
            bar.update(70)
        assert seen == [(40, 100), (-10, 100), (70, 100)]
        assert bar.n == 100

    def test_a_raise_inside_update_escapes_the_context_manager(self) -> None:
        class Cancel(Exception):
            pass

        def cancel(delta: int, total: int) -> None:
            raise Cancel

        bar = _progress_class(cancel)(total=10)
        with pytest.raises(Cancel), bar:
            bar.update(1)

    def test_the_no_op_surface_the_xet_reporter_probes(self) -> None:
        bridge = _progress_class(lambda delta, total: None)
        # A callable class-level update_transfer makes the Xet reporter route
        # both its bars through update() alone (no double counting).
        assert callable(bridge.update_transfer)
        bar = bridge(total=10)
        bar.update_transfer(5)  # absorbed, not forwarded as file bytes
        bar.set_postfix_str("1.2MB/s", refresh=False)
        bar.set_transfer_postfix_str("1.2MB/s", refresh=False)
        bar.refresh()
        bar.close()
        assert bar.n == 0  # update_transfer is deliberately a no-op


class TestHfHome:
    """HF_HOME must be exported before the library is first imported (D12)."""

    def test_importing_the_client_module_does_not_import_the_library(self) -> None:
        # A fresh interpreter: importing the module must have no side effects.
        script = (
            "import sys; import hugging_raid.hub.client; print('huggingface_hub' in sys.modules)"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, check=True
        )
        assert result.stdout.strip() == "False"

    def test_the_default_factory_exports_hf_home_before_the_library_freezes_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("HF_HOME", raising=False)
        hf_home = tmp_path / "hf"
        script = (
            "from pathlib import Path\n"
            "from hugging_raid.hub.client import RealHubClient\n"
            f"client = RealHubClient(Path({str(hf_home)!r}))\n"
            "client._import_library_api()\n"
            "import os\n"
            "import huggingface_hub.constants as constants\n"
            "print(os.environ['HF_HOME'])\n"
            "print(constants.HF_HOME)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", script], capture_output=True, text=True, check=True
        )
        exported, frozen = result.stdout.splitlines()
        assert exported == str(hf_home)
        assert Path(frozen) == hf_home  # the library froze our value at import time

    def test_a_pre_imported_library_with_another_hf_home_is_warned_about_once(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        # This very test module has the library imported; its baked HF_HOME
        # cannot be a pytest temporary directory, so the mismatch is real.
        import hugging_raid.hub.client as module

        assert "huggingface_hub" in sys.modules
        monkeypatch.setattr(module, "_hf_home_warning_emitted", False)
        with caplog.at_level(logging.WARNING, logger="hugging_raid.hub.client"):
            RealHubClient(tmp_path / "hf")
            RealHubClient(tmp_path / "hf")  # a second client does not repeat it
        warnings = [record for record in caplog.records if "HF_HOME" in record.getMessage()]
        assert len(warnings) == 1

    def test_no_warning_when_the_baked_hf_home_matches(
        self, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
    ) -> None:
        from huggingface_hub import constants

        import hugging_raid.hub.client as module

        monkeypatch.setattr(module, "_hf_home_warning_emitted", False)
        with caplog.at_level(logging.WARNING, logger="hugging_raid.hub.client"):
            RealHubClient(Path(constants.HF_HOME))
        assert not [record for record in caplog.records if "HF_HOME" in record.getMessage()]


class TestCardReachesTheClassifier:
    """The captured card fires §4's parameter-dtype row, offline and pure."""

    def test_the_dtype_label_fires_from_a_manifest_built_with_the_described_hub(
        self, tmp_path: Path
    ) -> None:
        fake = FakeApi(info=_recorded("model_info_blobs_rich.json"))
        hub = _client(fake, tmp_path).describe(REPO_ID).hub
        assert hub.card, "the rich response carries safetensors parameters"
        manifest = Manifest(
            repo_id=REPO_ID,
            requested_revision="main",
            revision=SHA,
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[UpstreamFile(path="model.safetensors", size=1)],
            files=[ArchivedFile(path="model.safetensors", size=1, sha256="b" * 64)],
            total_size=1,
            hub=hub,
            tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
        )

        result = classify(manifest, lambda _name: None)  # no repository files

        assert result.format == ["safetensors"]
        # The BF16 count in hub.card is the only quantization signal there is.
        assert result.quantization == ["bf16"]
        assert result.runtime == ["unknown"]

    def test_an_empty_card_leaves_the_dtype_row_unknown(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_minimal.json")
        info.safetensors = None
        hub = _client(FakeApi(info=info), tmp_path).describe(REPO_ID).hub
        assert hub.card == {}
        manifest = Manifest(
            repo_id=REPO_ID,
            requested_revision="main",
            revision=SHA,
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[UpstreamFile(path="model.safetensors", size=1)],
            files=[ArchivedFile(path="model.safetensors", size=1, sha256="b" * 64)],
            total_size=1,
            hub=hub,
            tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
        )

        result = classify(manifest, lambda _name: None)

        assert result.quantization == ["unknown"]
