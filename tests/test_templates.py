"""Unit tests for questvector.core.templates."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

import questvector
from questvector.core.models import MissionTemplate, TemplateCategory
from questvector.core.templates import (
    find_template_file,
    list_template_files,
    load_template,
    template_id_from_filename,
    validate_template,
    validate_template_file,
    write_template,
)
from questvector.exceptions import ValidationError

RECONCILED_SCHEMA_YAML = """
schema_version: "1.0"
mission_id: sr-cloud-architect
metadata:
  title: Senior Cloud Architect
  author: Jane Contributor
  version: "1.0.0"
  description: A test of the reconciled schema.
  tags: [cloud, architecture]

categories:
  - name: cloud
    weight: 0.7
    keywords: [aws, terraform]
  - name: leadership
    weight: 0.3
    keywords: [mentoring]

jd_analysis:
  gap_coverage_threshold: 0.5
  red_flag_phrases:
    - "unrealistic requirement"
    - "vague job scope"

output_formatting:
  target_page_budget: 2
  tone_style: executive-tactical
"""

VALID_YAML = """
id: test-template
title: Test Role
categories:
  - name: cloud
    weight: 0.6
    keywords: [aws, terraform]
  - name: leadership
    weight: 0.4
    keywords: [mentoring]
"""

INVALID_WEIGHT_YAML = """
id: test-template
title: Test Role
categories:
  - name: cloud
    weight: 0.3
    keywords: [aws]
  - name: leadership
    weight: 0.3
    keywords: [mentoring]
"""


def _write(tmp_path: Path, content: str, name: str = "template.yaml") -> Path:
    path = tmp_path / name
    path.write_text(content, encoding="utf-8")
    return path


def test_load_template_valid_yaml(tmp_path: Path) -> None:
    path = _write(tmp_path, VALID_YAML)
    template = load_template(path)
    assert template.template_id == "test-template"
    assert len(template.categories) == 2
    assert template.categories[0].weight == 0.6


def test_load_template_defaults_id_and_title_to_filename_stem(tmp_path: Path) -> None:
    minimal = "categories:\n  - name: a\n    weight: 1.0\n"
    path = _write(tmp_path, minimal, name="my-role.yaml")
    template = load_template(path)
    assert template.template_id == "my-role"
    assert template.title == "my-role"


def test_load_template_malformed_yaml_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "id: [unclosed")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_non_mapping_root_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "- just\n- a\n- list\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_missing_categories_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "id: x\ntitle: y\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_category_missing_weight_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "categories:\n  - name: a\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_category_non_numeric_weight_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "categories:\n  - name: a\n    weight: not-a-number\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_category_not_a_mapping_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "categories:\n  - just-a-string\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_category_keywords_not_a_list_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "categories:\n  - name: a\n    weight: 1.0\n    keywords: not-a-list\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_validate_template_within_tolerance_is_valid() -> None:
    template = MissionTemplate("t", "T", (TemplateCategory("a", 0.5), TemplateCategory("b", 0.5)))
    _, result = validate_template(template)
    assert result.valid is True
    assert result.fixed is False


def test_validate_template_out_of_tolerance_without_fix_is_invalid() -> None:
    template = MissionTemplate("t", "T", (TemplateCategory("a", 0.3), TemplateCategory("b", 0.3)))
    _, result = validate_template(template, fix=False)
    assert result.valid is False
    assert result.fixed is False


def test_validate_template_with_fix_rescales_to_one() -> None:
    """R6: validation rescales category weights to sum to 1.00 when asked."""
    template = MissionTemplate("t", "T", (TemplateCategory("a", 0.3), TemplateCategory("b", 0.3)))
    fixed, result = validate_template(template, fix=True)
    assert result.valid is True
    assert result.fixed is True
    assert abs(fixed.weight_sum() - 1.0) < 0.005


def test_validate_template_fix_with_zero_weight_sum_raises() -> None:
    template = MissionTemplate("t", "T", (TemplateCategory("a", 0.0), TemplateCategory("b", 0.0)))
    with pytest.raises(ValidationError):
        validate_template(template, fix=True)


def test_write_template_round_trips(tmp_path: Path) -> None:
    template = MissionTemplate(
        "t", "Title", (TemplateCategory("a", 0.5, ("aws", "terraform")), TemplateCategory("b", 0.5))
    )
    path = tmp_path / "out.yaml"
    write_template(template, path)

    reloaded = load_template(path)
    assert reloaded.template_id == "t"
    assert reloaded.categories[0].keywords == ("aws", "terraform")


def test_validate_template_file_persists_fix(tmp_path: Path) -> None:
    path = _write(tmp_path, INVALID_WEIGHT_YAML)

    result = validate_template_file(path, fix=True)

    assert result.fixed is True
    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    total_weight = sum(c["weight"] for c in on_disk["categories"])
    assert abs(total_weight - 1.0) < 0.005


def test_validate_template_file_without_fix_leaves_file_unchanged(tmp_path: Path) -> None:
    path = _write(tmp_path, INVALID_WEIGHT_YAML)
    original = path.read_text(encoding="utf-8")

    result = validate_template_file(path, fix=False)

    assert result.valid is False
    assert path.read_text(encoding="utf-8") == original


# --- Reconciled schema (mission_id/metadata/jd_analysis/output_formatting) ---


def test_load_template_reconciled_schema_parses_all_sections(tmp_path: Path) -> None:
    path = _write(tmp_path, RECONCILED_SCHEMA_YAML, name="sr-cloud-architect.qv-mission.yaml")

    template = load_template(path)

    assert template.template_id == "sr-cloud-architect"
    assert template.title == "Senior Cloud Architect"
    assert template.author == "Jane Contributor"
    assert template.version == "1.0.0"
    assert template.description == "A test of the reconciled schema."
    assert template.tags == ("cloud", "architecture")
    assert template.red_flag_phrases == ("unrealistic requirement", "vague job scope")
    assert template.gap_coverage_threshold == 0.5
    assert template.tone_style == "executive-tactical"
    assert template.target_page_budget == 2


def test_load_template_legacy_flat_schema_still_works(tmp_path: Path) -> None:
    # Pre-reconciliation shape: top-level id/title, no metadata/jd_analysis/output_formatting.
    path = _write(tmp_path, VALID_YAML)

    template = load_template(path)

    assert template.template_id == "test-template"
    assert template.title == "Test Role"
    assert template.author is None
    assert template.red_flag_phrases == ()
    assert template.gap_coverage_threshold is None


def test_load_template_metadata_title_wins_over_a_flat_title(tmp_path: Path) -> None:
    """Both legacy and current title present: the current one (metadata.title) is used."""
    path = _write(
        tmp_path,
        "mission_id: both\ntitle: Flat Title\nmetadata:\n  title: Metadata Title\n"
        "categories:\n  - name: a\n    weight: 1.0\n",
    )

    template = load_template(path)

    assert template.template_id == "both"
    assert template.title == "Metadata Title"


def test_load_template_metadata_not_a_mapping_raises(tmp_path: Path) -> None:
    path = _write(tmp_path, "categories:\n  - name: a\n    weight: 1.0\nmetadata: not-a-mapping\n")
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_jd_analysis_not_a_mapping_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "categories:\n  - name: a\n    weight: 1.0\njd_analysis: not-a-mapping\n"
    )
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_red_flag_phrases_not_a_list_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "categories:\n  - name: a\n    weight: 1.0\njd_analysis:\n  red_flag_phrases: not-a-list\n",
    )
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_gap_coverage_threshold_non_numeric_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "categories:\n  - name: a\n    weight: 1.0\n"
        "jd_analysis:\n  gap_coverage_threshold: not-a-number\n",
    )
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_output_formatting_not_a_mapping_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path, "categories:\n  - name: a\n    weight: 1.0\noutput_formatting: not-a-mapping\n"
    )
    with pytest.raises(ValidationError):
        load_template(path)


def test_load_template_target_page_budget_non_integer_raises(tmp_path: Path) -> None:
    path = _write(
        tmp_path,
        "categories:\n  - name: a\n    weight: 1.0\n"
        "output_formatting:\n  target_page_budget: not-a-number\n",
    )
    with pytest.raises(ValidationError):
        load_template(path)


def test_write_template_round_trips_reconciled_fields(tmp_path: Path) -> None:
    template = MissionTemplate(
        template_id="t",
        title="Title",
        categories=(TemplateCategory("a", 1.0, ("aws",)),),
        author="Someone",
        version="2.0.0",
        description="Desc",
        tags=("a", "b"),
        red_flag_phrases=("bad phrase",),
        gap_coverage_threshold=0.6,
        tone_style="concise",
        target_page_budget=1,
    )
    path = tmp_path / "out.qv-mission.yaml"

    write_template(template, path)
    reloaded = load_template(path)

    assert reloaded.author == "Someone"
    assert reloaded.version == "2.0.0"
    assert reloaded.description == "Desc"
    assert reloaded.tags == ("a", "b")
    assert reloaded.red_flag_phrases == ("bad phrase",)
    assert reloaded.gap_coverage_threshold == 0.6
    assert reloaded.tone_style == "concise"
    assert reloaded.target_page_budget == 1

    on_disk = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert on_disk["mission_id"] == "t"
    assert on_disk["schema_version"] == "1.0"


# --- Template file discovery helpers ---


def test_template_id_from_filename_strips_compound_extension() -> None:
    assert template_id_from_filename("devops-senior-mgr.qv-mission.yaml") == "devops-senior-mgr"
    assert template_id_from_filename("devops-senior-mgr.qv-mission.yml") == "devops-senior-mgr"


def test_template_id_from_filename_strips_plain_extension() -> None:
    assert template_id_from_filename("legacy-template.yaml") == "legacy-template"


def test_find_template_file_searches_dirs_in_order(tmp_path: Path) -> None:
    starter = tmp_path / "starter"
    community = tmp_path / "community"
    starter.mkdir()
    community.mkdir()
    (starter / "role-a.qv-mission.yaml").write_text(
        "categories:\n  - name: a\n    weight: 1.0\n", encoding="utf-8"
    )
    (community / "role-b.qv-mission.yaml").write_text(
        "categories:\n  - name: b\n    weight: 1.0\n", encoding="utf-8"
    )

    found_a = find_template_file([starter, community], "role-a")
    found_b = find_template_file([starter, community], "role-b")
    found_missing = find_template_file([starter, community], "role-c")

    assert found_a == starter / "role-a.qv-mission.yaml"
    assert found_b == community / "role-b.qv-mission.yaml"
    assert found_missing is None


def test_list_template_files_deduplicates_by_id(tmp_path: Path) -> None:
    directory = tmp_path / "templates"
    directory.mkdir()
    # Same mission id, two on-disk conventions -- should count as one template.
    (directory / "role.qv-mission.yaml").write_text("categories: []\n", encoding="utf-8")
    (directory / "role.yaml").write_text("categories: []\n", encoding="utf-8")
    (directory / "other.yaml").write_text("categories: []\n", encoding="utf-8")
    (directory / "notes.txt").write_text("ignore me", encoding="utf-8")

    files = list_template_files(directory)

    assert len(files) == 2
    assert not any(f.name == "notes.txt" for f in files)


def test_list_template_files_on_missing_directory_returns_empty(tmp_path: Path) -> None:
    assert list_template_files(tmp_path / "does-not-exist") == []


def test_repository_templates_are_valid_and_the_community_folder_exists() -> None:
    """R7, R20: the boilerplate and every template under templates/ validate."""
    root = Path(__file__).resolve().parents[1] / "templates"
    assert (root / "community").is_dir()
    files = sorted(root.rglob("*.yaml"))
    assert root / "boilerplate.qv-mission.yaml" in files
    for path in files:
        assert validate_template_file(path).valid, path


def test_load_template_normalizes_keyword_variants(tmp_path: Path) -> None:
    """R2: template keywords are normalized the same way as posting and dossier text."""
    path = _write(
        tmp_path,
        "categories:\n  - name: a\n    weight: 1.0\n    keywords: [CI/CD, SOC 2, K8s, aws]\n",
    )

    assert load_template(path).categories[0].keywords == ("cicd", "soc2", "kubernetes", "aws")


def test_load_template_keyword_with_two_tokens_raises(tmp_path: Path) -> None:
    """R2: a keyword that isn't exactly one token after normalization is rejected."""
    path = _write(
        tmp_path,
        "mission_id: m1\ncategories:\n  - name: a\n    weight: 1.0\n"
        "    keywords: [active directory]\n",
    )

    with pytest.raises(ValidationError, match=r"m1.*active directory"):
        load_template(path)


def test_load_template_keywords_that_collapse_to_one_are_deduplicated(tmp_path: Path) -> None:
    """R2: keywords that normalize to the same form collapse to a single keyword."""
    path = _write(
        tmp_path,
        "categories:\n  - name: a\n    weight: 1.0\n    keywords: [cicd, CI/CD, ci-cd, aws]\n",
    )

    assert load_template(path).categories[0].keywords == ("cicd", "aws")


def test_every_starter_template_keyword_is_already_normalized() -> None:
    """R2: no starter keyword changes on load, so templates and the normalizer stay in sync."""
    starter_dir = Path(questvector.__file__).parent / "data" / "starter_templates"
    files = list_template_files(starter_dir)
    assert files
    for path in files:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        declared = [tuple(c.get("keywords", [])) for c in raw["categories"]]
        loaded = [c.keywords for c in load_template(path).categories]
        assert loaded == declared, path.name


@pytest.mark.parametrize("keyword", ["it", "the", "x", "Not", "Experience"])
def test_load_template_refuses_a_keyword_matching_ignores(tmp_path: Path, keyword: str) -> None:
    """R6: a stopword or one-letter keyword could never match, so it is refused by name."""
    path = _write(
        tmp_path,
        "mission_id: m1\ncategories:\n  - name: tools\n    weight: 1.0\n"
        f"    keywords: [aws, {keyword}]\n",
    )

    with pytest.raises(ValidationError, match=rf"m1.*tools.*{keyword}"):
        load_template(path)


def test_validate_template_file_refuses_a_keyword_matching_ignores(tmp_path: Path) -> None:
    """R6: `qv template validate` goes through the same loader, so it refuses it too."""
    path = _write(tmp_path, "categories:\n  - name: a\n    weight: 1.0\n    keywords: [it]\n")

    with pytest.raises(ValidationError, match=r"'it'"):
        validate_template_file(path)


def test_a_plain_yml_file_is_a_template_too(tmp_path: Path) -> None:
    """Legacy extension: a bare ``.yml`` is listed, found by id and loaded."""
    directory = tmp_path / "templates"
    directory.mkdir()
    path = directory / "old-role.yml"
    path.write_text("id: old-role\ncategories:\n  - name: a\n    weight: 1.0\n", encoding="utf-8")

    assert template_id_from_filename("old-role.yml") == "old-role"
    assert list_template_files(directory) == [path]
    assert find_template_file([directory], "old-role") == path
    assert load_template(path).template_id == "old-role"


def test_find_template_file_falls_back_to_a_legacy_yaml_and_prefers_the_current_name(
    tmp_path: Path,
) -> None:
    """Legacy extension: ``<id>.yaml`` is found when it is the only file, and loses to
    ``<id>.qv-mission.yaml`` when both exist."""
    legacy_only = tmp_path / "a"
    both = tmp_path / "b"
    legacy_only.mkdir()
    both.mkdir()
    body = "categories:\n  - name: a\n    weight: 1.0\n"
    (legacy_only / "role.yaml").write_text(body, encoding="utf-8")
    (both / "role.yaml").write_text(body, encoding="utf-8")
    (both / "role.qv-mission.yaml").write_text(body, encoding="utf-8")

    assert find_template_file([legacy_only], "role") == legacy_only / "role.yaml"
    assert find_template_file([both], "role") == both / "role.qv-mission.yaml"
