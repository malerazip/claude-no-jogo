# Claude no Jogo

Plugin do Decky Loader para conversar com o Claude sobre o jogo que você está jogando, sem sair dele.

- **Print da tela + jogo detectado:** ele vê o que está na tela e sabe qual jogo está aberto.
- **Voz em português:** no jogo, segure **L4 + R4**, fale e solte. Ele tira print, entende a pergunta e responde em voz e por notificação. Tudo o que você fala é entendido no próprio Deck.
- **Memória do personagem:** guarda sua build, nível, itens e decisões de cada jogo e usa isso em toda resposta. Atualiza sozinho quando você conta algo novo; dá para ver, editar e apagar em "Meu personagem".
- **Um projeto e uma conversa por jogo:** troca sozinho quando você muda de jogo e retoma a conversa daquele jogo. Cada jogo tem uma pasta em `~/ClaudeNoJogo/Jogos/<nome do jogo>/` com `instrucoes.md` (regras só daquele jogo), `arquivos/` (guias, anotações, prints que ele consulta), `projeto.json` (sites preferidos e modelo padrão), `memoria.txt` e `conversas/`. Path of Exile 2 e The Witcher 3 já vêm com projeto pronto.
- **Path of Building 2 (PoE2):** em "Projeto deste jogo", instale o PoB2 e cole o link do pobb.in da sua build. O Claude passa a calcular DPS, vida e resistências pelo próprio PoB2 antes de recomendar item, gema ou passiva.
- **Vários prints numa pergunta:** tire prints com Steam + R1 no jogo (quantos quiser, até 8). Eles aparecem em "Prints desta pergunta" e vão todos juntos na próxima pergunta, digitada, falada ou rápida.
- **Comparar itens:** botão rápido que lê os itens da tela e diz qual usar na sua build.
- **Usa a sua assinatura do Claude** (via Claude Code), sem pagar API à parte.

Baseado no [Decky LLM](https://github.com/tetractius/Decky-LLM) (BSD 3-Clause). Veja `NOTICE.md`.

## Instalar

1. No Modo Jogo: `···` → Decky (tomada) → engrenagem → **Geral** → ative **Modo Desenvolvedor**.
2. Aba **Desenvolvedor** → **Install Plugin from URL** → cole:
   `https://raw.githubusercontent.com/malerazip/claude-no-jogo/main/release/claude-no-jogo.zip`
3. Claude Code (uma vez, no Modo Desktop, Konsole): `curl -fsSL https://claude.ai/install.sh | bash` e depois `~/.local/bin/claude auth login`.
4. Abra **Claude no Jogo** → **Configurações**: instale a voz e, no projeto do PoE2, o Path of Building 2.

## Atualizar

Quando sai uma versão nova no GitHub (pasta `release/` do repositório), o plugin avisa ao abrir e em Configurações → Atualizações aparece **Atualizar para X** (também funciona com um zip novo na pasta Downloads). O Decky pede confirmação e confere o arquivo. Configurações, projetos, conversas, voz e PoB2 continuam (os downloads grandes ficam em `~/.local/share/claude-no-jogo`).

## Usar

- **No jogo, por voz:** segure L4 + R4, fale ("qual desses cetros eu uso?"), solte.
- **No menu:** perguntas rápidas (um toque: print + pergunta), campo de texto, botão **Falar a pergunta**.
- **Meu personagem:** mostra o que ele lembra deste jogo. Conte numa pergunta ("sou Caçadora Spirit Walker nível 18, build de lacaios") e ele guarda.

## Desenvolvimento

```
pnpm install
make test      # testes Python e JS
make package   # gera claude-no-jogo.zip
```
