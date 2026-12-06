"""Tests for public and staff-console template CSS coverage."""

from pathlib import Path

from scripts.css_coverage import (
    defined_classes,
    missing_dynamic,
    missing_static,
    used_classes,
)


def test_defined_classes_includes_nested_console_stylesheets(tmp_path: Path) -> None:
    """Include classes from both the public and nested console builds."""
    (tmp_path / "site.css").write_text(".public-card { color: red; }", encoding="utf-8")
    admin_assets = tmp_path / "admin" / "assets"
    admin_assets.mkdir(parents=True)
    (admin_assets / "console.css").write_text(
        ".console-panel { color: blue; }", encoding="utf-8"
    )

    assert defined_classes(tmp_path) >= {"public-card", "console-panel"}


def test_conditional_class_branches_are_checked_as_separate_tokens(
    tmp_path: Path,
) -> None:
    """Each conditional class branch is analyzed without joining alternatives."""
    template = tmp_path / "conditional.html"
    template.write_text(
        '<div class="d-flex{% if inline %} gap-2{% else %} modal-footer{% endif %}">'
        '<span class="c-badge--{% if danger %}danger{% else %}neutral{% endif %}">'
        "</div>",
        encoding="utf-8",
    )

    static, dynamic = used_classes(template)

    assert static == {
        "d-flex",
        "gap-2",
        "modal-footer",
        "c-badge--danger",
        "c-badge--neutral",
    }
    assert dynamic == set()


def test_dynamic_class_suffixes_remain_checked() -> None:
    """A variable suffix still requires a matching defined class."""
    assert missing_dynamic("c-badge--\x01", set()) == ["c-badge--*"]


def test_static_class_is_not_covered_by_a_longer_class_name() -> None:
    """A BEM element or unrelated prefix cannot mask a missing class."""
    assert missing_static("did-you-mean", {"did-you-mean__link"})


def test_incomplete_class_prefix_with_defined_variants_is_dynamic() -> None:
    """A dangling conditional prefix is covered only by matching variants."""
    assert not missing_static("badge-ui--", {"badge-ui--free", "badge-ui--paid"})


def test_output_tags_are_not_treated_as_literal_class_names(tmp_path: Path) -> None:
    """Template tags that emit class values are treated as dynamic."""
    template = tmp_path / "output_tag.html"
    template.write_text(
        "<div class=\"{% cycle 'first' 'second' %}\">", encoding="utf-8"
    )

    static, dynamic = used_classes(template)

    assert static == set()
    assert dynamic == {"\x01"}
