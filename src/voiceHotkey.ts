/** Hold L4 + R4 in game to ask Claude by voice about what is on screen.
 *
 * Steam forwards controller button events to its UI; we listen there (the
 * same API decky-voicemode uses), start recording when both back buttons are
 * down, and on release capture the frame, transcribe, ask and read the answer
 * aloud. The answer also arrives as a notification that opens the full chat.
 */

import { toaster } from "@decky/api";
import { Navigation } from "@decky/ui";

import { ApiError, api } from "./api";
import { describeError, toastPreview, truncate } from "./lib/format";
import { CHAT_ROUTE } from "./routes";
import { runningGame } from "./runningGame";

// Steam's button ids for the back grips.
const L4 = 44;
const R4 = 45;

const held = new Set<number>();
let recording = false;
let busy = false;
let registration: { unregister?: () => void } | null = null;

function memoryNote(added: string[] | undefined): string {
  if (!added || added.length === 0) return "";
  return `Memória: ${truncate(added.join("; "), 60)}`;
}

async function startRecording() {
  if (recording || busy) return;
  recording = true;
  try {
    await api.voiceStart();
    toaster.toast({ title: "🎤 Ouvindo…", body: "Fale e solte L4 + R4 para perguntar.", duration: 2500 });
  } catch (err) {
    recording = false;
    toaster.toast({
      title: "Voz indisponível",
      body: truncate(err instanceof ApiError ? describeError(err) : String(err), 160),
      duration: 6000,
    });
  }
}

async function stopAndAsk() {
  if (!recording) return;
  recording = false;
  busy = true;
  toaster.toast({ title: "Pensando…", body: "Entendendo a pergunta e olhando a tela.", duration: 3000 });
  try {
    const result = await api.voiceStopAndAsk(runningGame(), true);
    toaster.toast({
      title: truncate(result.transcript ?? "Resposta", 60),
      body: toastPreview(result.reply),
      subtext: memoryNote(result.memory?.added) || undefined,
      duration: 12000,
      onClick: () => Navigation.Navigate(CHAT_ROUTE),
    });
  } catch (err) {
    toaster.toast({
      title: "Não consegui responder",
      body: truncate(err instanceof ApiError ? describeError(err) : String(err), 160),
      duration: 8000,
    });
  } finally {
    busy = false;
  }
}

function onButton(button: number, pressed: boolean) {
  if (button !== L4 && button !== R4) return;
  if (pressed) held.add(button);
  else held.delete(button);
  if (held.has(L4) && held.has(R4)) void startRecording();
  else if (recording) void stopAndAsk();
}

function onInput(...args: any[]) {
  // Steam has passed both (controller, button, pressed) and a list of
  // {nA: button, bS: pressed} messages, depending on the client version.
  if (Array.isArray(args[0])) {
    for (const message of args[0]) onButton(Number(message?.nA), Boolean(message?.bS));
  } else {
    onButton(Number(args[1]), Boolean(args[2]));
  }
}

/** Listen for the shortcut, or stop listening. Safe to call repeatedly. */
export function setVoiceHotkey(enabled: boolean): void {
  if (enabled && !registration) {
    try {
      registration =
        (window as any).SteamClient?.Input?.RegisterForControllerInputMessages?.(onInput) ?? null;
    } catch {
      registration = null;
    }
  } else if (!enabled && registration) {
    registration.unregister?.();
    registration = null;
    held.clear();
    if (recording) {
      recording = false;
      void api.voiceCancel().catch(() => {});
    }
  }
}
