from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from jso_core.errors import InvalidInput
from jso_core.profile import Contact, Filters, load_profile, save_profile

EXAMPLE_DIR = Path(__file__).resolve().parents[3] / "config"


def _copy_examples(tmp_path: Path) -> Path:
    tmp_path.joinpath("profile.md").write_text(
        (EXAMPLE_DIR / "profile.example.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    tmp_path.joinpath("resume.md").write_text(
        (EXAMPLE_DIR / "resume.example.md").read_text(encoding="utf-8"), encoding="utf-8"
    )
    tmp_path.joinpath("profile.yaml").write_text(
        (EXAMPLE_DIR / "profile.example.yaml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    return tmp_path


def _write_yaml(path: Path, data: dict) -> None:
    path.write_text(yaml.safe_dump(data), encoding="utf-8")


def test_load_profile_reads_examples(tmp_path: Path) -> None:
    profile = load_profile(_copy_examples(tmp_path))
    assert profile.filters.roles == ("backend engineer", "platform engineer", "software engineer")
    assert profile.filters.exclude_titles == ("intern", "junior", "sales engineer")
    assert profile.filters.remote == ("fully_remote", "hybrid")
    assert profile.filters.min_salary == 85000
    assert profile.filters.stop_companies == ("acme corp", "umbrella staffing")
    assert profile.contact == Contact(
        name="Ada Nordmann",
        email="ada.nordmann@example.com",
        phone="+49 30 1234 5678",
        location="Berlin, Germany",
        linkedin="linkedin.com/in/adanordmann",
        github="github.com/adanordmann",
        website="https://adanordmann.example.com",
    )
    assert len(profile.hash) == 16


def test_missing_markdown_names_the_file(tmp_path: Path) -> None:
    with pytest.raises(InvalidInput, match="profile.md"):
        load_profile(tmp_path)
    (tmp_path / "profile.md").write_text("# Profile", encoding="utf-8")
    with pytest.raises(InvalidInput, match="resume.md"):
        load_profile(tmp_path)


def test_missing_yaml_gives_defaults(tmp_path: Path) -> None:
    (tmp_path / "profile.md").write_text("# Profile", encoding="utf-8")
    (tmp_path / "resume.md").write_text("# Resume", encoding="utf-8")
    profile = load_profile(tmp_path)
    assert profile.filters == Filters()
    assert profile.contact == Contact()


def test_unknown_filter_key_is_rejected(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    _write_yaml(directory / "profile.yaml", {"filters": {"rolez": ["backend"]}})
    with pytest.raises(InvalidInput, match="rolez"):
        load_profile(directory)


def test_unknown_contact_key_is_rejected(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    _write_yaml(directory / "profile.yaml", {"contact": {"emial": "x@example.com"}})
    with pytest.raises(InvalidInput, match="emial"):
        load_profile(directory)


def test_unknown_top_level_key_is_rejected(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    _write_yaml(directory / "profile.yaml", {"filter": {"roles": ["backend"]}})
    with pytest.raises(InvalidInput, match="filter"):
        load_profile(directory)


def test_invalid_remote_type_is_rejected(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    _write_yaml(directory / "profile.yaml", {"filters": {"remote": ["moon"]}})
    with pytest.raises(InvalidInput, match="moon"):
        load_profile(directory)


def test_stories_parses_example(tmp_path: Path) -> None:
    profile = load_profile(_copy_examples(tmp_path))
    stories = profile.stories()
    assert [title for title, _ in stories] == [
        "Cut checkout latency in half",
        "Migrated the billing pipeline with zero downtime",
    ]
    assert stories[0][1].startswith("Situation:")
    assert "Result:" in stories[1][1]


def test_hash_changes_with_profile_md(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    before = load_profile(directory).hash
    save_profile(directory, about_md="# Profile\n\nChanged.")
    assert load_profile(directory).hash != before


def test_hash_changes_with_resume_md(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    before = load_profile(directory).hash
    save_profile(directory, resume_md="# Resume\n\nChanged.")
    assert load_profile(directory).hash != before


def test_hash_changes_with_filters(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    before = load_profile(directory).hash
    save_profile(directory, filters={"roles": ["staff engineer"]})
    assert load_profile(directory).hash != before


def test_hash_ignores_yaml_key_order(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    before = load_profile(directory).hash
    raw = yaml.safe_load((directory / "profile.yaml").read_text(encoding="utf-8"))
    reordered = {
        "contact": dict(reversed(list(raw["contact"].items()))),
        "filters": dict(reversed(list(raw["filters"].items()))),
    }
    (directory / "profile.yaml").write_text(yaml.safe_dump(reordered, sort_keys=False), encoding="utf-8")
    assert load_profile(directory).hash == before


def test_hash_ignores_contact_changes(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    before = load_profile(directory).hash
    save_profile(directory, contact={"phone": "+49 30 9999 0000", "email": "new@example.com"})
    after = load_profile(directory)
    assert after.hash == before
    assert after.contact.phone == "+49 30 9999 0000"


def test_save_profile_round_trips(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    saved = save_profile(
        directory,
        about_md="# Profile\n\n## Stories\n\n### A win\n\nDid the thing.",
        resume_md="# Ada\n\n## Summary\n\nEngineer.",
        filters={"roles": ["Backend Engineer"], "min_salary": 90000, "remote": ["fully_remote"]},
        contact={"name": "Ada Nordmann", "email": "ada@example.com"},
    )
    reloaded = load_profile(directory)
    assert reloaded == saved
    assert reloaded.filters.roles == ("backend engineer",)
    assert reloaded.filters.min_salary == 90000
    assert reloaded.filters.remote == ("fully_remote",)
    assert reloaded.contact.email == "ada@example.com"
    assert reloaded.stories() == [("A win", "Did the thing.")]


def test_save_profile_keeps_other_section(tmp_path: Path) -> None:
    directory = _copy_examples(tmp_path)
    original = load_profile(directory)
    updated = save_profile(directory, filters={"roles": ["platform engineer"]})
    assert updated.filters.roles == ("platform engineer",)
    assert updated.contact == original.contact
