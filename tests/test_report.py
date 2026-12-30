"""The error report never carries secrets."""

from decky_llm import report


def test_redact_masks_keys_tokens_links_and_emails():
    text = report.redact(
        "key sk-ant-api03-abcdefghijklmnop and sk-proj-ABCDEFGHIJKLMNOPQRST\n"
        "Authorization: Bearer abcdefghijklmnopqrstuvwxyz\n"
        '"api_key": "supersecretvalue123"\n'
        "open https://claude.ai/oauth/authorize?code=xyz&state=abc\n"
        "logged in as jogador@example.com"
    )
    for leaked in ("sk-ant-api03", "sk-proj-ABC", "abcdefghijklmnopqrstuvwxyz",
                   "supersecretvalue123", "code=xyz", "jogador@example.com"):
        assert leaked not in text
    assert text.count("[oculto]") >= 6


def test_build_includes_sections_errors_and_log_tail(tmp_path):
    log = tmp_path / "plugin.log"
    log.write_text("".join(f"linha {i}\n" for i in range(500)) + "token=abcdef123456\n")
    errors = report.ErrorLog(size=2)
    errors.add("ask", {"code": "provider", "message": "Falhou", "detail": "sk-ant-api03-zzzzzzzzzzzz"})
    errors.add("voice_start", {"code": "voice", "message": "Sem microfone"})
    errors.add("take_screenshot", {"code": "capture", "message": "Sem captura"})

    text = report.build({"Versões": {"plugin": "0.4.0"}}, errors.items(), str(log))

    assert "== Versões ==" in text and '"plugin": "0.4.0"' in text
    assert "Sem microfone" in text and "Sem captura" in text
    assert "Falhou" not in text  # only the last two errors are kept
    assert "linha 499" in text and "linha 100\n" not in text
    assert "abcdef123456" not in text and "zzzzzzzzzzzz" not in text


def test_missing_log_is_reported_not_raised(tmp_path):
    text = report.build({}, [], str(tmp_path / "nope.log"))
    assert "log não encontrado" in text
    assert "nenhum erro" in text


def test_write_creates_folder(tmp_path):
    saved = report.write(str(tmp_path / "ClaudeNoJogo" / "relatorio-de-erro.txt"), "oi")
    assert saved["size"] == 2
