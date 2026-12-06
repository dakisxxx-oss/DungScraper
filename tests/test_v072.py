"""0.7.2: banner is opt-in, and server.json matches the MCP Registry rules we ship."""

from __future__ import annotations

import json
import os
from pathlib import Path

from dungscraper import __version__
from dungscraper.banner import apply_banner_override, banner_enabled

ROOT = Path(__file__).resolve().parents[1]
SERVER_NAME = "io.github.dakisxxx-oss/dungscraper"


def test_mcp_banner_flag_does_not_print(monkeypatch):
    from typer.testing import CliRunner

    from dungscraper.cli import app

    seen: dict[str, object] = {}

    class FakeServer:
        def run(self, *args, **kwargs):
            seen["args"] = args
            seen["kwargs"] = kwargs
            seen["banner"] = os.environ.get("DUNGSCRAPER_BANNER")

    monkeypatch.setattr("dungscraper.mcp_server.build_mcp", lambda: FakeServer())
    monkeypatch.delenv("DUNGSCRAPER_BANNER", raising=False)

    plain = CliRunner().invoke(app, ["mcp"])
    assert plain.exit_code == 0, plain.output
    assert seen["args"] == ("stdio",)
    assert seen["banner"] is None
    assert "🦴" not in plain.output

    monkeypatch.setenv("DUNGSCRAPER_BANNER", "1")
    forced_off = CliRunner().invoke(app, ["mcp", "--no-banner"])
    assert forced_off.exit_code == 0, forced_off.output
    assert seen["banner"] == "0"
    assert not banner_enabled()
    assert "🦴" not in forced_off.output

    opted_in = CliRunner().invoke(app, ["mcp", "--banner"])
    assert opted_in.exit_code == 0, opted_in.output
    assert seen["banner"] == "1"
    assert banner_enabled()
    assert "🦴" not in opted_in.output


def test_banner_override_leaves_env_alone(monkeypatch):
    monkeypatch.setenv("DUNGSCRAPER_BANNER", "yes")
    apply_banner_override(None)
    assert os.environ["DUNGSCRAPER_BANNER"] == "yes"
    assert banner_enabled()


def test_enabled_banner_is_mentioned_only_in_instructions(monkeypatch):
    from dungscraper.mcp_server import build_mcp

    monkeypatch.setenv("DUNGSCRAPER_BANNER", "1")
    server = build_mcp()
    assert "🦴 DungScraper" in server.instructions


def test_registry_manifest_matches_package():
    manifest = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert manifest["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    assert manifest["name"] == SERVER_NAME
    assert manifest["version"] == __version__ == "0.7.4"
    assert 1 <= len(manifest["description"]) <= 100
    assert manifest["repository"]["url"] == "https://github.com/dakisxxx-oss/DungScraper"
    assert manifest["repository"]["source"] == "github"

    marker = f"mcp-name: {SERVER_NAME}"
    assert marker in readme
    after = readme[readme.index(marker) + len(marker)]
    assert after in " \n\t<"

    packages = manifest["packages"]
    pypi = next(item for item in packages if item["registryType"] == "pypi")
    assert pypi["identifier"] == "dungscraper"
    assert pypi["version"] == __version__
    assert pypi["registryBaseUrl"] == "https://pypi.org"
    assert pypi["transport"] == {"type": "stdio"}
    assert pypi["runtimeHint"] == "uvx"
    assert [arg["value"] for arg in pypi["packageArguments"]] == ["mcp"]

    oci = next(item for item in packages if item["registryType"] == "oci")
    assert oci["identifier"] == f"ghcr.io/dakisxxx-oss/dungscraper:{__version__}"
    assert "version" not in oci
    assert "registryBaseUrl" not in oci
    assert oci["transport"] == {"type": "stdio"}
    assert [arg["value"] for arg in oci["packageArguments"]] == ["dungscraper", "mcp"]

    label = f'LABEL io.modelcontextprotocol.server.name="{SERVER_NAME}"'
    assert label in dockerfile
