from __future__ import annotations

import gzip
import sqlite3
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request

import pytest

from protein3d.ingestion.string_client import (
    build_crosswalk,
    build_download_url,
    canonical_edge_key,
    download_file,
    iter_detailed_interactions,
    iter_uniprot_aliases,
)
from protein3d.ingestion.string_crawler import _register_edge_observation

pytestmark = pytest.mark.unit


def _gzip_file(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    with gzip.open(path, "wt", encoding="utf-8") as output:
        output.write(text)
    return path


def test_download_url_is_pinned_and_taxon_filtered() -> None:
    assert build_download_url(resource="protein.aliases") == (
        "https://stringdb-static.org/download/protein.aliases.v12.5/"
        "9606.protein.aliases.v12.5.txt.gz"
    )
    assert "10090." in build_download_url(taxon_id=10090, resource="protein.links.detailed")
    with pytest.raises(ValueError):
        build_download_url(release="latest", resource="protein.aliases")


def test_alias_parser_supports_taxon_prefixed_and_species_specific_rows(tmp_path: Path) -> None:
    path = _gzip_file(
        tmp_path,
        "aliases.gz",
        "#string_protein_id\talias\tsource\n"
        "9606.ENSP0001\tP12345\tUniProt_AC\n"
        "9606.ENSP0002\tGENE1\tEnsembl_HGNC\n",
    )
    assert list(iter_uniprot_aliases(path)) == [("9606.ENSP0001", "P12345", "UniProt_AC")]


def test_alias_parser_supports_four_column_global_format(tmp_path: Path) -> None:
    path = _gzip_file(
        tmp_path,
        "aliases.gz",
        "#species_ncbi_taxon_id\tprotein_id\talias\tsource\n"
        "9606\tENSP0001\tP12345\tUniProt_AC\n"
        "10090\tENSMUSP1\tQ99999\tUniProt_AC\n",
    )
    assert list(iter_uniprot_aliases(path)) == [("9606.ENSP0001", "P12345", "UniProt_AC")]


def test_crosswalk_rejects_many_to_one_and_one_to_many_aliases() -> None:
    cohort = {"P12345": "protein-a", "Q12345": "protein-b", "R12345": "protein-c"}
    aliases = iter(
        [
            ("9606.ENSP1", "P12345", "UniProt_AC"),
            ("9606.ENSP2", "P12345", "UniProt_AC"),
            ("9606.ENSP3", "Q12345", "UniProt_AC"),
            ("9606.ENSP3", "R12345", "UniProt_AC"),
        ]
    )
    rows, resolved, counts = build_crosswalk(cohort, aliases)
    assert resolved == {}
    assert counts == {"mapped": 0, "unresolved": 0, "ambiguous": 3}
    assert all(row["mapping_status"] == "ambiguous" for row in rows)


def test_crosswalk_resolves_only_unambiguous_exact_aliases() -> None:
    rows, resolved, counts = build_crosswalk(
        {"P12345": "protein-a", "Q12345": "protein-b"},
        iter(
            [
                ("9606.ENSP1", "P12345", "UniProt_AC"),
                ("9606.ENSP2", "Q12345", "UniProt_AC"),
            ]
        ),
    )
    assert resolved == {"9606.ENSP1": "protein-a", "9606.ENSP2": "protein-b"}
    assert counts == {"mapped": 2, "unresolved": 0, "ambiguous": 0}
    assert rows[0]["uniprot_accession"] == "P12345"


def test_detailed_links_preserve_all_native_score_channels(tmp_path: Path) -> None:
    path = _gzip_file(
        tmp_path,
        "links.gz",
        "#protein1\tprotein2\tneighborhood\tfusion\tcooccurence\tcoexpression\texperimental\tdatabase\ttextmining\tcombined_score\n"
        "9606.ENSP1\t9606.ENSP2\t1\t2\t3\t4\t5\t6\t7\t850\n",
    )
    edge = next(iter_detailed_interactions(path))
    assert edge.combined_score == 850
    assert edge.evidence_scores == {
        "neighborhood": 1,
        "fusion": 2,
        "cooccurrence": 3,
        "coexpression": 4,
        "experimental": 5,
        "database": 6,
        "textmining": 7,
    }


def test_detailed_links_reject_scores_outside_native_range(tmp_path: Path) -> None:
    path = _gzip_file(
        tmp_path,
        "links.gz",
        "9606.ENSP1\t9606.ENSP2\t1\t2\t3\t4\t5\t6\t7\t1001\n",
    )
    with pytest.raises(RuntimeError, match="native 0..1000"):
        next(iter_detailed_interactions(path))


def test_undirected_key_is_order_independent() -> None:
    assert canonical_edge_key("12.5", 9606, "9606.B", "9606.A") == canonical_edge_key(
        "12.5", 9606, "9606.A", "9606.B"
    )


def test_download_resumes_from_existing_partial_file(tmp_path: Path) -> None:
    destination = tmp_path / "source.txt.gz"
    partial = destination.with_suffix(destination.suffix + ".part")
    partial.write_bytes(b"part")

    class _Response:
        def __init__(self) -> None:
            self.status = 206
            self.headers = {"Content-Range": "bytes 4-6/7"}
            self._read = False

        def __enter__(self) -> _Response:
            return self

        def __exit__(
            self,
            exc_type: object | None,
            exc_value: object | None,
            traceback: object | None,
        ) -> None:
            return None

        def read(self, _size: int = -1) -> bytes:
            if not self._read:
                self._read = True
                return b"ial"
            return b""

    captured: dict[str, str | float | None] = {}

    def fake_urlopen(request: Request, timeout: float) -> _Response:
        captured["range"] = request.get_header("Range")
        captured["timeout"] = timeout
        return _Response()

    with patch("protein3d.ingestion.string_client.urlopen", side_effect=fake_urlopen):
        result = download_file("https://example.invalid/source", destination, max_retries=0)

    assert captured["range"] == "bytes=4-"
    assert result.attempts == 1
    assert destination.read_bytes() == b"partial"


def test_disk_backed_edge_index_deduplicates_and_detects_conflicts() -> None:
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE seen_edges (edge_key TEXT PRIMARY KEY, "
        "combined_score INTEGER NOT NULL, evidence_json TEXT NOT NULL)"
    )
    assert _register_edge_observation(connection, "edge-1", 850, '{"experimental":5}') == (
        True,
        False,
    )
    assert _register_edge_observation(connection, "edge-1", 850, '{"experimental":5}') == (
        False,
        False,
    )
    assert _register_edge_observation(connection, "edge-1", 900, '{"experimental":7}') == (
        False,
        True,
    )
    assert connection.execute("SELECT COUNT(*) FROM seen_edges").fetchone() == (1,)
    connection.close()


def test_iter_ensembl_uniprot_aliases_only_yields_exact_namespace(tmp_path: Path) -> None:
    from protein3d.ingestion.string_client import iter_ensembl_uniprot_aliases

    aliases_path = tmp_path / "aliases.txt.gz"
    with gzip.open(aliases_path, "wt", encoding="utf-8") as output:
        output.write("9606\tENSP00000363412\tA0A024R161\tEnsembl_UniProt\n")
        output.write("9606\tENSP00000363412\tA0A024R161\tEnsembl_HGNC\n")
        output.write("10090\tENSP00000363412\tA0A024R161\tEnsembl_UniProt\n")
        output.write("9606\tENSP00000363412\tA0A024R161\tUniProt_AC\n")

    assert list(iter_ensembl_uniprot_aliases(aliases_path, 9606)) == [
        ("9606.ENSP00000363412", "A0A024R161", "Ensembl_UniProt")
    ]


def test_detailed_links_parse_native_whitespace_format_and_header(tmp_path: Path) -> None:
    path = _gzip_file(
        tmp_path,
        "links-whitespace.gz",
        "protein1 protein2 neighborhood fusion cooccurence coexpression "
        "experimental database textmining combined_score\\n"
        "9606.ENSP00000000233 9606.ENSP00000000412 0 0 0 97 0 0 151 200\\n",
    )

    edge = next(iter_detailed_interactions(path))

    assert edge.string_id_a == "9606.ENSP00000000233"
    assert edge.string_id_b == "9606.ENSP00000000412"
    assert edge.evidence_scores == {
        "neighborhood": 0,
        "fusion": 0,
        "cooccurrence": 0,
        "coexpression": 97,
        "experimental": 0,
        "database": 0,
        "textmining": 151,
    }
    assert edge.combined_score == 200


def test_detailed_links_reject_malformed_whitespace_row_with_line_number(
    tmp_path: Path,
) -> None:
    path = _gzip_file(
        tmp_path,
        "links-malformed.gz",
        "protein1 protein2 neighborhood fusion cooccurence coexpression "
        "experimental database textmining combined_score\\n"
        "9606.ENSP1 9606.ENSP2 1 2 3\\n",
    )

    with pytest.raises(RuntimeError, match="line 2, received 5"):
        next(iter_detailed_interactions(path))
