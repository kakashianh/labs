"""Unit tests for the initial package bootstrap."""

import pytest

import protein3d
from protein3d.cli import build_parser


def test_package_exposes_version() -> None:
    assert protein3d.__version__ == "0.1.0"


def test_cli_parser_has_expected_program_name() -> None:
    parser = build_parser()
    assert parser.prog == "protein3d"



def test_string_crawl_requires_aliases_checksum_pin() -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["string-crawl"])
    args = parser.parse_args(
        ["string-crawl", "--expected-aliases-sha256", "a" * 64]
    )
    assert args.expected_aliases_sha256 == "a" * 64
