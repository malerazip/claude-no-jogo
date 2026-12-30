"""Finding newer versions of the plugin."""

import json
import zipfile

from decky_llm import update


def _plugin_zip(path, version, name="claude-no-jogo"):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("claude-no-jogo/package.json", json.dumps({"name": name, "version": version}))
        archive.writestr("claude-no-jogo/main.py", "x")


def _installed(tmp_path, version):
    plugin = tmp_path / "plugin"
    plugin.mkdir()
    (plugin / "package.json").write_text(json.dumps({"name": "claude-no-jogo", "version": version}))
    return str(plugin)


def test_versions_compare_as_numbers():
    assert update.parse_version("0.10.0") > update.parse_version("0.9.9")
    assert update.parse_version("v1.2.3") == (1, 2, 3)
    assert update.parse_version("lixo") == (0, 0, 0)


def test_newest_zip_in_downloads_is_offered_with_checksum(tmp_path):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    _plugin_zip(home / "Downloads" / "claude-no-jogo.zip", "0.6.0")
    _plugin_zip(home / "Downloads" / "claude-no-jogo (1).zip", "0.7.0")
    _plugin_zip(home / "Downloads" / "claude-no-jogo-velho.zip", "0.4.0")
    _plugin_zip(home / "Downloads" / "claude-no-jogo-outro.zip", "9.0.0", name="outro-plugin")
    result = update.check(_installed(tmp_path, "0.5.0"), str(home))
    assert result["current"] == "0.5.0"
    assert result["update"]["version"] == "0.7.0"
    assert result["update"]["artifact"].startswith("file://")
    assert len(result["update"]["sha256"]) == 64


def test_nothing_newer_means_no_update(tmp_path):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    _plugin_zip(home / "Downloads" / "claude-no-jogo.zip", "0.5.0")
    assert update.check(_installed(tmp_path, "0.5.0"), str(home))["update"] is None


def test_broken_zip_is_ignored(tmp_path):
    home = tmp_path / "home"
    (home / "Downloads").mkdir(parents=True)
    (home / "Downloads" / "claude-no-jogo.zip").write_bytes(b"not a zip")
    assert update.check(_installed(tmp_path, "0.5.0"), str(home))["update"] is None


def test_offline_update_link_does_not_break_the_check(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    result = update.check(_installed(tmp_path, "0.5.0"), str(home), "https://127.0.0.1:9/x.json")
    assert result["update"] is None and result["onlineError"]
