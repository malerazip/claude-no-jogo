# Claude no Jogo — notas para o Claude

Plugin do Decky Loader (Steam Deck) do Alexandre, baseado no Decky LLM. Backend em Python
(`main.py`, `py_modules/decky_llm/`), frontend em React/TypeScript (`src/`). Interface e textos
em português do Brasil.

## Publicar uma versão nova
1. Suba a versão em `package.json` (semver).
2. `make test` precisa passar (pytest + vitest + typecheck).
3. Commit e push para `main`.
4. `NOTES="o que mudou" scripts/release.sh` — cria o release `vX.Y.Z` no GitHub com
   `claude-no-jogo.zip` e `update.json`. O plugin lê
   `releases/latest/download/update.json` e oferece "Atualizar para X" (o Decky confere o SHA-256).

## Cuidados
- Downloads grandes (voz, PoB2) ficam em `~/.local/share/claude-no-jogo`: o Decky roda
  `_uninstall` em toda atualização e isso apaga a pasta de runtime.
- `bin/whisper-cli` (estático) e `bin/libluajit-5.1.so.2` (glibc ≥ 2.29) são compilados à parte.
- O servidor MCP do PoB2 (Path of Assistant) é fixado num commit revisado, com SHA-256.
