"""Parsing the Add input (MILESTONES.md section 5, step 1).

Pure functions, offline: every accepted spelling becomes a repository id and
maybe a revision; everything else is one error type with a message a human
can act on.
"""

from __future__ import annotations

import pytest

from hugging_raid.hub.parse import ParsedRepoInput, RepoInputError, parse_repo_input


class TestAccepted:
    def test_plain_hub_url(self) -> None:
        assert parse_repo_input("https://huggingface.co/org/model-name") == ParsedRepoInput(
            repo_id="org/model-name"
        )

    def test_trailing_slash(self) -> None:
        assert parse_repo_input("https://huggingface.co/org/model-name/") == ParsedRepoInput(
            repo_id="org/model-name"
        )

    def test_query_string_is_ignored(self) -> None:
        assert parse_repo_input(
            "https://huggingface.co/org/model-name?duplicate=true&sort=downloads"
        ) == ParsedRepoInput(repo_id="org/model-name")

    def test_tree_suffix_gives_the_revision(self) -> None:
        assert parse_repo_input(
            "https://huggingface.co/org/model-name/tree/v2.1"
        ) == ParsedRepoInput(repo_id="org/model-name", revision="v2.1")

    def test_tree_revision_with_slashes_stays_whole(self) -> None:
        assert parse_repo_input(
            "https://huggingface.co/org/model-name/tree/refs/pr/6"
        ) == ParsedRepoInput(repo_id="org/model-name", revision="refs/pr/6")

    def test_tree_suffix_with_trailing_slash_and_query(self) -> None:
        assert parse_repo_input(
            "https://huggingface.co/org/model-name/tree/main/?x=1"
        ) == ParsedRepoInput(repo_id="org/model-name", revision="main")

    def test_www_host(self) -> None:
        assert parse_repo_input("https://www.huggingface.co/org/model-name") == ParsedRepoInput(
            repo_id="org/model-name"
        )

    def test_short_host_alias(self) -> None:
        assert parse_repo_input("https://hf.co/org/model-name/tree/main") == ParsedRepoInput(
            repo_id="org/model-name", revision="main"
        )

    def test_http_scheme(self) -> None:
        assert parse_repo_input("http://huggingface.co/org/model-name") == ParsedRepoInput(
            repo_id="org/model-name"
        )

    def test_surrounding_whitespace(self) -> None:
        assert parse_repo_input("  https://huggingface.co/org/model-name\n") == ParsedRepoInput(
            repo_id="org/model-name"
        )

    def test_hf_uri(self) -> None:
        assert parse_repo_input("hf://org/model-name") == ParsedRepoInput(repo_id="org/model-name")

    def test_hf_uri_with_three_slashes(self) -> None:
        assert parse_repo_input("hf:///org/model-name") == ParsedRepoInput(repo_id="org/model-name")

    def test_hf_uri_with_trailing_slash(self) -> None:
        assert parse_repo_input("hf://org/model-name/") == ParsedRepoInput(repo_id="org/model-name")

    def test_bare_repo_id(self) -> None:
        assert parse_repo_input("Qwen/Qwen2.5-0.5B-Instruct") == ParsedRepoInput(
            repo_id="Qwen/Qwen2.5-0.5B-Instruct"
        )


class TestRejected:
    @pytest.mark.parametrize(
        "text",
        [
            "",
            "   ",
            "\t\n",
        ],
    )
    def test_empty(self, text: str) -> None:
        with pytest.raises(RepoInputError, match="paste"):
            parse_repo_input(text)

    def test_another_host(self) -> None:
        with pytest.raises(RepoInputError, match="not the Hugging Face Hub"):
            parse_repo_input("https://github.com/org/model-name")

    def test_another_scheme(self) -> None:
        with pytest.raises(RepoInputError, match="not a way to name a repository"):
            parse_repo_input("ftp://huggingface.co/org/model-name")

    def test_host_without_a_repository(self) -> None:
        with pytest.raises(RepoInputError, match="no repository"):
            parse_repo_input("https://huggingface.co/models")

    def test_tree_without_a_revision(self) -> None:
        with pytest.raises(RepoInputError, match="no revision"):
            parse_repo_input("https://huggingface.co/org/model-name/tree/")

    def test_page_paths_after_the_repository(self) -> None:
        with pytest.raises(RepoInputError, match="not something this app can archive from"):
            parse_repo_input("https://huggingface.co/org/model-name/blob/main/README.md")

    def test_resolve_path_into_a_file(self) -> None:
        with pytest.raises(RepoInputError, match="not something this app can archive from"):
            parse_repo_input("https://huggingface.co/org/model-name/resolve/main/config.json")

    def test_hf_uri_of_one_file(self) -> None:
        with pytest.raises(RepoInputError, match="names a repository"):
            parse_repo_input("hf://org/model-name/config.json")

    def test_hf_uri_without_a_name(self) -> None:
        with pytest.raises(RepoInputError, match="names a repository"):
            parse_repo_input("hf://org")

    def test_bare_id_with_three_parts(self) -> None:
        with pytest.raises(RepoInputError, match="exactly one namespace and one name"):
            parse_repo_input("org/name/extra")

    def test_bare_id_with_one_part(self) -> None:
        with pytest.raises(RepoInputError, match="exactly one namespace and one name"):
            parse_repo_input("just-a-name")

    def test_id_with_characters_we_cannot_map(self) -> None:
        with pytest.raises(RepoInputError, match="letters, digits, dot, dash"):
            parse_repo_input("org/model name")

    def test_revision_that_traverses(self) -> None:
        with pytest.raises(RepoInputError, match="not a revision"):
            parse_repo_input("https://huggingface.co/org/model-name/tree/../etc")

    def test_every_failure_is_the_one_error_type(self) -> None:
        rejects = [
            "",
            "https://github.com/a/b",
            "ftp://huggingface.co/a/b",
            "https://huggingface.co/only-one",
            "https://huggingface.co/a/b/tree/",
            "https://huggingface.co/a/b/blob/main/f",
            "hf://a",
            "hf://a/b/c",
            "a/b/c",
            "a b/c",
            "https://huggingface.co/a/b/tree/../x",
        ]
        for text in rejects:
            with pytest.raises(RepoInputError):
                parse_repo_input(text)


class TestMessages:
    def test_every_message_says_what_was_wrong_and_names_the_input(self) -> None:
        with pytest.raises(RepoInputError) as caught:
            parse_repo_input("org/model name")
        message = str(caught.value)
        assert "letters, digits, dot, dash" in message
        assert "org/model name" in message
