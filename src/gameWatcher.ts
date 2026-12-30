/** Follow the running game: when it changes, switch to that game's
 *  conversation and say so with a short notification. */

import { toaster } from "@decky/api";

import { api } from "./api";
import { runningGame } from "./runningGame";

const CHECK_MS = 4000;

let timer: ReturnType<typeof setInterval> | null = null;
let lastKey = "";

function keyOf(game: ReturnType<typeof runningGame>): string {
  if (!game) return "";
  return game.appid ? `app-${game.appid}` : `name-${game.name}`;
}

async function check() {
  const game = runningGame();
  const key = keyOf(game);
  // No game: keep the current conversation (see ChatSession.sync_game).
  if (!key || key === lastKey) return;
  lastKey = key;
  try {
    const result = await api.syncGame(game);
    if (result.switched) {
      toaster.toast({
        title: `Claude no Jogo · ${result.game}`,
        body: result.resumed ? "Conversa deste jogo retomada." : "Nova conversa para este jogo.",
        duration: 3500,
      });
    }
  } catch {
    lastKey = ""; // try again on the next tick
  }
}

export function startGameWatcher(): void {
  if (timer) return;
  void check();
  timer = setInterval(() => void check(), CHECK_MS);
}

export function stopGameWatcher(): void {
  if (timer) clearInterval(timer);
  timer = null;
  lastKey = "";
}
