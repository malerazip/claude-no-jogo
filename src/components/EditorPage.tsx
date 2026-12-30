/** Full-screen, line-by-line editor for a game's instructions or memory.
 *
 * Steam's text field is single-line, so each line gets its own field. A line
 * can also be dictated: tap the microphone, speak, tap again.
 */

import { useEffect, useState } from "react";
import { DialogButton, Focusable, Navigation, Spinner, TextField } from "@decky/ui";
import { FaMicrophone, FaPlus, FaSave, FaStop, FaTimes, FaArrowUp } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError } from "../lib/format";
import { EDITOR_ROUTE } from "../routes";
import { runningGame } from "../runningGame";

export type EditorTarget = "instrucoes" | "memoria";

let target: EditorTarget = "instrucoes";

/** Open the editor for one of the running game's texts. */
export function openEditor(which: EditorTarget) {
  target = which;
  Navigation.CloseSideMenus();
  Navigation.Navigate(EDITOR_ROUTE);
}

const TITLES: Record<EditorTarget, string> = {
  instrucoes: "Instruções",
  memoria: "Memória do personagem",
};

const HINTS: Record<EditorTarget, string> = {
  instrucoes: "Uma regra por linha. Ex.: \"Nunca sugira gastar o ouro que estou guardando\".",
  memoria: "Um fato por linha. Ex.: \"Nível 18\", \"Cetro: Clamor Oponente\". Ele também atualiza sozinho.",
};

export function EditorPage() {
  const which = target;
  const game = runningGame();
  const [lines, setLines] = useState<string[] | null>(null);
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = async () => {
      try {
        const text =
          which === "instrucoes"
            ? (await api.getProject(game)).instructions ?? ""
            : (await api.getMemory(game)).text;
        const loaded = text.split("\n").map((line) => line.trimEnd());
        setLines(loaded.length && loaded.some(Boolean) ? loaded : [""]);
      } catch (err) {
        setError(err instanceof ApiError ? describeError(err) : String(err));
        setLines([""]);
      }
    };
    void load();
  }, []);

  if (!game) {
    return (
      <div style={{ padding: "60px 24px" }}>Abra um jogo para editar o projeto dele.</div>
    );
  }
  if (lines === null) {
    return (
      <div style={{ padding: "60px 24px" }}>
        <Spinner style={{ height: 24 }} />
      </div>
    );
  }

  const setLine = (index: number, value: string) =>
    setLines(lines.map((line, i) => (i === index ? value : line)));
  const removeLine = (index: number) => {
    const next = lines.filter((_, i) => i !== index);
    setLines(next.length ? next : [""]);
  };
  const moveUp = (index: number) => {
    if (index === 0) return;
    const next = [...lines];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    setLines(next);
  };

  const dictate = async () => {
    setError(null);
    if (!recording) {
      try {
        await api.voiceStart();
        setRecording(true);
      } catch (err) {
        setError(err instanceof ApiError ? describeError(err) : String(err));
      }
      return;
    }
    setRecording(false);
    setBusy(true);
    try {
      const { text } = await api.voiceTranscribe();
      const next = lines.length === 1 && !lines[0].trim() ? [] : [...lines];
      setLines([...next, text]);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  const save = async () => {
    setBusy(true);
    setError(null);
    try {
      const text = lines.map((line) => line.trim()).filter(Boolean).join("\n");
      if (which === "instrucoes") await api.setProjectInstructions(game, text);
      else await api.setMemory(game, text);
      setMessage("Salvo.");
      setTimeout(() => Navigation.NavigateBack(), 600);
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div style={{ padding: "50px 24px 80px", overflowY: "auto", height: "100%", boxSizing: "border-box" }}>
      <div style={{ fontSize: 22, fontWeight: 500 }}>
        {TITLES[which]} · {game.name}
      </div>
      <div style={{ fontSize: 13, opacity: 0.7, margin: "6px 0 16px" }}>{HINTS[which]}</div>

      <Focusable style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        {lines.map((line, index) => (
          <Focusable
            key={index}
            flow-children="horizontal"
            style={{ display: "flex", gap: 8, alignItems: "center" }}
          >
            <div style={{ width: 24, opacity: 0.5, textAlign: "right" }}>{index + 1}</div>
            <div style={{ flex: 1 }}>
              <TextField value={line} onChange={(e) => setLine(index, e.target.value)} />
            </div>
            <DialogButton
              style={{ minWidth: 0, width: 44, padding: 0 }}
              onClick={() => moveUp(index)}
              disabled={index === 0}
            >
              <FaArrowUp />
            </DialogButton>
            <DialogButton
              style={{ minWidth: 0, width: 44, padding: 0 }}
              onClick={() => removeLine(index)}
            >
              <FaTimes />
            </DialogButton>
          </Focusable>
        ))}
      </Focusable>

      <Focusable flow-children="horizontal" style={{ display: "flex", gap: 8, marginTop: 16 }}>
        <DialogButton onClick={() => setLines([...lines, ""])}>
          <FaPlus style={{ marginRight: 8 }} />
          Nova linha
        </DialogButton>
        <DialogButton onClick={() => void dictate()} disabled={busy}>
          {recording ? (
            <FaStop style={{ marginRight: 8, color: "#ff6060" }} />
          ) : (
            <FaMicrophone style={{ marginRight: 8 }} />
          )}
          {recording ? "Parar e escrever" : "Ditar uma linha"}
        </DialogButton>
        <DialogButton onClick={() => void save()} disabled={busy}>
          {busy ? <Spinner style={{ height: 16, marginRight: 8 }} /> : <FaSave style={{ marginRight: 8 }} />}
          Salvar
        </DialogButton>
        <DialogButton onClick={() => Navigation.NavigateBack()}>Cancelar</DialogButton>
      </Focusable>

      {message && <div style={{ marginTop: 12, color: "#8fd18f" }}>{message}</div>}
      {error && <div style={{ marginTop: 12, color: "#ff8080" }}>{error}</div>}
    </div>
  );
}
