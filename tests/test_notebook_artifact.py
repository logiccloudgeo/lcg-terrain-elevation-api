"""Structural tests for the topographic-profile notebook and demonstration input."""

from __future__ import annotations

import ast
import csv
import json
import re
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

PROJECT_ROOT = Path(__file__).resolve().parents[1]
NOTEBOOK_PATH = PROJECT_ROOT / "notebooks" / "topographic_profile.ipynb"
EXAMPLES_PATH = PROJECT_ROOT / "notebooks" / "elevation_api_examples.ipynb"
NOTEBOOK_PATHS = [NOTEBOOK_PATH, EXAMPLES_PATH]
SAMPLE_PATH = PROJECT_ROOT / "sample_data" / "florida_profile_points.csv"


def test_topographic_profile_notebook_is_valid_json_with_compilable_code() -> None:
    notebook = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))

    assert notebook["nbformat"] == 4
    assert notebook["nbformat_minor"] == 5
    assert len(notebook["cells"]) >= 20

    cell_ids: set[str] = set()
    for position, cell in enumerate(notebook["cells"], start=1):
        assert cell["cell_type"] in {"code", "markdown"}
        assert cell["id"] not in cell_ids
        cell_ids.add(cell["id"])

        if cell["cell_type"] == "code":
            source = "".join(cell["source"])
            compile(source, f"{NOTEBOOK_PATH}:cell-{position}", "exec")


def test_florida_profile_sample_has_ordered_valid_coordinates() -> None:
    with SAMPLE_PATH.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))

    assert len(rows) >= 2
    assert set(rows[0]) >= {"db_key", "sequence", "latitude", "longitude"}

    keys = [row["db_key"] for row in rows]
    sequences = [int(row["sequence"]) for row in rows]
    latitudes = [float(row["latitude"]) for row in rows]
    longitudes = [float(row["longitude"]) for row in rows]

    assert len(keys) == len(set(keys))
    assert sequences == sorted(sequences)
    assert len(sequences) == len(set(sequences))
    assert all(-90.0 <= latitude <= 90.0 for latitude in latitudes)
    assert all(-180.0 <= longitude <= 180.0 for longitude in longitudes)


def test_profile_notebook_input_file_exists() -> None:
    source = NOTEBOOK_PATH.read_text(encoding="utf-8")
    match = re.search(r'\\"sample_data\\" / \\"([^"\\]+)\\"', source)

    assert match is not None
    assert (PROJECT_ROOT / "sample_data" / match.group(1)).is_file()


# Standalone use


class BusyThenReady(BaseHTTPRequestHandler):
    statuses: list[int] = []

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        self.do_GET()

    def do_GET(self) -> None:
        status = self.statuses.pop(0)
        self.send_response(status)
        if status != 200:
            self.send_header("Retry-After", "0")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def busy_service() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), BusyThenReady)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def notebook_code(path: Path) -> str:
    cells = json.loads(path.read_text(encoding="utf-8"))["cells"]
    return "\n".join("".join(cell["source"]) for cell in cells if cell["cell_type"] == "code")


@pytest.mark.parametrize("path", NOTEBOOK_PATHS, ids=lambda path: path.stem)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_notebooks_retry_a_busy_service(
    path: Path, method: str, busy_service: str, monkeypatch
) -> None:
    monkeypatch.setattr("urllib3.util.retry.time.sleep", lambda _seconds: None)
    function = next(
        node
        for node in ast.parse(notebook_code(path)).body
        if isinstance(node, ast.FunctionDef) and node.name == "create_session"
    )
    names = {
        "HTTPAdapter": HTTPAdapter,
        "Retry": Retry,
        "SERVICE_BASE_URL": busy_service,
        "requests": requests,
    }
    exec(compile(ast.Module([function], []), str(path), "exec"), names)
    BusyThenReady.statuses = [429, 502, 503, 200]

    with names["create_session"]("test") as session:
        response = session.request(method, f"{busy_service}/v1/batch", data=b"{}", timeout=5)

    assert response.status_code == 200
    assert BusyThenReady.statuses == []


@pytest.mark.parametrize("path", NOTEBOOK_PATHS, ids=lambda path: path.stem)
def test_notebooks_send_every_request_with_retries(path: Path) -> None:
    code = notebook_code(path)

    assert "requests.get(" not in code
    assert "requests.post(" not in code


def test_profile_notebook_default_input_matches_the_sample_file() -> None:
    match = re.search(r'PASTED_TABLE = """(.+?)"""', notebook_code(NOTEBOOK_PATH), re.DOTALL)
    assert match is not None
    pasted = list(csv.DictReader(match.group(1).replace(r"\t", "\t").splitlines(), delimiter="\t"))
    with SAMPLE_PATH.open(encoding="utf-8", newline="") as stream:
        sample = list(csv.DictReader(stream))

    assert 'INPUT_MODE = "pasted_text"' in notebook_code(NOTEBOOK_PATH)
    assert pasted == [
        {key: row[key] for key in ("sequence", "latitude", "longitude")} for row in sample
    ]
