"""Smoke test for the installed command-line entry point."""

import subprocess

import pytest


@pytest.mark.integration
def test_cli_help_starts_successfully() -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "protein3d", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "Protein 3D structure" in result.stdout


@pytest.mark.integration
def test_alphafold_crawl_help_exposes_safe_sample_options() -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "protein3d", "alphafold-crawl", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--sample-limit" in result.stdout
    assert "--manifest" in result.stdout


@pytest.mark.integration
def test_uniprot_bootstrap_help_exposes_safe_sample_and_full_modes() -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "protein3d", "uniprot-bootstrap", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--sample-limit" in result.stdout
    assert "--all" in result.stdout
    assert "--proteome" in result.stdout
    assert "--manifest" in result.stdout


@pytest.mark.integration
def test_structure_parse_help_exposes_bounded_options() -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "protein3d", "structure-parse", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--limit" in result.stdout
    assert "--manifest" in result.stdout
    assert "--output-dir" in result.stdout


@pytest.mark.integration
def test_uniprot_resolve_help_exposes_chunk_and_refresh_options() -> None:
    result = subprocess.run(
        ["uv", "run", "--locked", "protein3d", "uniprot-resolve", "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert "--chunk-size" in result.stdout
    assert "--chunk-index" in result.stdout
    assert "--refresh-cache" in result.stdout
