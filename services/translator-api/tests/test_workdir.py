"""TRANSLATOR_WORKDIR: the folder the translator is started in (step 5a).

In the container both the translator and this API are Python packages called
"app". `python -m app.main` runs the "app" found in the current folder, so the
API must start the translator from the translator's folder (/app).
"""

import sys

import pytest
from fastapi.testclient import TestClient
from helpers import KEY, submit, wait_until_finished

from app.main import create_app


def make_other_app(folder, marker):
    """A second package called "app", like the translator's, that leaves a mark."""
    pkg = folder / "app"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "main.py").write_text(f"open({str(marker)!r}, 'w').write('translator ran')\n")


def test_translator_runs_from_workdir(tmp_path):
    translator_dir = tmp_path / "translator"
    marker = tmp_path / "marker"
    make_other_app(translator_dir, marker)
    command = [sys.executable, "-m", "app.main"]  # like the real TRANSLATOR_CMD
    with TestClient(create_app(KEY, "de,it", command, tmp_path / "data", workdir=translator_dir)) as c:
        wait_until_finished(c, submit(c))
    # The other "app" ran, not this API's app.main
    assert marker.read_text() == "translator ran"


def test_missing_workdir_refuses_to_start(tmp_path):
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", ["true"], tmp_path, workdir=tmp_path / "nope")


def test_workdir_from_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("TRANSLATOR_WORKDIR", str(tmp_path / "nope"))
    with pytest.raises(RuntimeError):
        create_app(KEY, "de,it", ["true"], tmp_path)
