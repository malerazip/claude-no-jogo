import { useEffect, useRef, useState } from "react";
import {
  ButtonItem,
  DropdownItem,
  Focusable,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Spinner,
  TextField,
} from "@decky/ui";
import {
  FaBolt,
  FaCommentDots,
  FaExpand,
  FaMicrophone,
  FaStop,
  FaTrash,
  FaUserEdit,
  FaVolumeMute,
} from "react-icons/fa";

import { ApiError, api } from "../api";
import { askInBackground } from "../quick";
import { CHAT_ROUTE } from "../routes";
import { runningGame } from "../runningGame";
import {
  activeModels,
  describeError,
  describeTier,
  formatUsage,
  shortModelName,
  truncate,
} from "../lib/format";
import {
  TIERS,
  type AskResult,
  type PluginSettings,
  type QuickQuestion,
  type Screenshot,
  type Tier,
  type Turn,
} from "../types";
import { Transcript } from "./Transcript";
import { openEditor } from "./EditorPage";
import { AlbumSection } from "./AlbumSection";
import { UpdateBanner } from "./UpdateBanner";
import { ReportButton } from "./ReportButton";
import { ConversationsSection, ProjectSection } from "./ProjectSection";

/** The quick-access-menu panel: capture, ask, read, get back to the game. */
export function ChatPanel() {
  const [screenshot, setScreenshot] = useState<Screenshot | null>(null);
  const [history, setHistory] = useState<Turn[]>([]);
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState<null | "capture" | "ask" | "voice">(null);
  const [recording, setRecording] = useState(false);
  const [albumKey, setAlbumKey] = useState(0);
  const [heard, setHeard] = useState<string | null>(null);
  const [memory, setMemory] = useState<string>("");
  const [memoryNote, setMemoryNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [last, setLast] = useState<AskResult | null>(null);
  const [settings, setSettings] = useState<PluginSettings | null>(null);
  // A question the backend is answering that this panel did not start --
  // typically a one-press question asked before the menu closed.
  const [pending, setPending] = useState<string | null>(null);
  // A screenshot taken after the conversation started, not yet sent.
  const [, setFreshCapture] = useState(false);

  // The backend owns the conversation, so re-opening the panel mid-chat has to
  // pull the transcript rather than start from an empty local array. While a
  // question is in flight, keep polling until its answer lands.
  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const state = await api.getHistory();
        if (cancelled) return;
        setHistory(state.history);
        setPending(state.pending);
        if (state.pending) timer = setTimeout(load, 1000);
      } catch {
        /* An empty panel is a fine failure mode here. */
      }
    };
    // Switch to the running game's conversation first, then show it.
    api
      .syncGame(runningGame())
      .catch(() => null)
      .finally(() => void load());
    api
      .getSettings()
      .then((loaded) => {
        if (!cancelled) setSettings(loaded);
      })
      .catch(() => {
        /* No presets is a fine failure mode too. */
      });
    api
      .getMemory(runningGame())
      .then((loaded) => {
        if (!cancelled) setMemory(loaded.text);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, []);

  const idle = busy === null && pending === null;

  // Keep the newest message in view: the box opens scrolled to the end and
  // follows each new answer.
  const conversationBox = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const box = conversationBox.current;
    if (box) box.scrollTop = box.scrollHeight;
  }, [history]);

  const quickQuestions = (settings?.quick_questions ?? []).filter((q) =>
    q.question.trim(),
  );
  const closeMenu = settings?.quick_close_menu ?? true;
  const models = settings ? activeModels(settings) : null;
  const modelFor = (tier: Tier) => (models ? models[tier] : "");

  const onChatTier = (tier: Tier) =>
    run("ask", async () => {
      setSettings(await api.updateSettings({ chat_tier: tier }));
    });

  const run = async (kind: "capture" | "ask" | "voice", work: () => Promise<void>) => {
    setBusy(kind);
    setError(null);
    try {
      await work();
    } catch (err) {
      setError(
        err instanceof ApiError
          ? describeError(err)
          : `Erro inesperado: ${String(err)}`,
      );
    } finally {
      setBusy(null);
    }
  };

  const onQuick = (preset: QuickQuestion) => {
    if (closeMenu) {
      // The menu closes and this panel unmounts; the answer comes back as a
      // toast. See src/quick.ts.
      void askInBackground(preset.question, preset.tier, preset.lookup);
      return;
    }
    void run("ask", async () => {
      const result = await api.captureAndAsk(
        preset.question,
        preset.tier,
        runningGame(),
        preset.lookup,
      );
      if (result.screenshot) setScreenshot(result.screenshot);
      afterAnswer(result);
    });
  };

  const onAsk = () =>
    run("ask", async () => {
      const asked = question.trim();
      if (!asked) {
        setError("Escreva uma pergunta primeiro.");
        return;
      }
      const result = await api.ask(asked, undefined, runningGame());
      afterAnswer(result);
      setQuestion("");
    });

  const afterAnswer = (result: AskResult) => {
    setAlbumKey((key) => key + 1); // the prints went with this answer
    setLast(result);
    setHistory(result.history);
    setFreshCapture(false);
    const added = result.memory?.added ?? [];
    const removed = result.memory?.removed ?? [];
    if (added.length || removed.length) {
      api.getMemory(runningGame()).then((m) => setMemory(m.text)).catch(() => {});
      setMemoryNote(
        [added.length ? `Salvo: ${added.join("; ")}` : "", removed.length ? `Removido: ${removed.join("; ")}` : ""]
          .filter(Boolean)
          .join(" · "),
      );
    } else {
      setMemoryNote(null);
    }
  };

  const onVoice = async () => {
    if (!recording) {
      setError(null);
      setHeard(null);
      try {
        await api.voiceStart();
        setRecording(true);
      } catch (err) {
        setError(err instanceof ApiError ? describeError(err) : String(err));
      }
      return;
    }
    setRecording(false);
    await run("voice", async () => {
      const result = await api.voiceStopAndAsk(runningGame(), false);
      setHeard(result.transcript ?? null);
      afterAnswer(result);
    });
  };

  const onCancelVoice = async () => {
    setRecording(false);
    await api.voiceCancel().catch(() => {});
  };

  const onClearMemory = () =>
    run("ask", async () => {
      await api.clearMemory(runningGame());
      setMemory("");
    });

  const onReset = () =>
    run("ask", async () => {
      await api.resetChat();
      setHistory([]);
      setScreenshot(null);
      setLast(null);
      setFreshCapture(false);
    });

  const openFullChat = () => {
    Navigation.CloseSideMenus();
    Navigation.Navigate(CHAT_ROUTE);
  };

  return (
    <>
      <UpdateBanner />
      {quickQuestions.length > 0 && (
        <PanelSection title="Perguntas rápidas">
          {quickQuestions.map((preset, index) => (
            <PanelSectionRow key={`${index}-${preset.question}`}>
              <ButtonItem
                layout="below"
                disabled={!idle}
                onClick={() => onQuick(preset)}
              >
                <div style={{ display: "flex", alignItems: "center", width: "100%" }}>
                  <FaBolt style={{ marginRight: 8, flexShrink: 0 }} />
                  <span style={{ flex: 1, textAlign: "left" }}>{preset.question}</span>
                  <span style={{ fontSize: 11, opacity: 0.6, marginLeft: 8 }}>
                    {shortModelName(modelFor(preset.tier))}
                  </span>
                </div>
              </ButtonItem>
            </PanelSectionRow>
          ))}
          {settings?.include_context && (
            <PanelSectionRow>
              <div style={{ fontSize: 12, opacity: 0.85 }}>
                Jogo: {runningGame()?.name ?? "nenhum detectado"}
              </div>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <div style={{ fontSize: 12, opacity: 0.7 }}>
              {closeMenu
                ? "Tira print do jogo e pergunta. O menu fecha e a resposta aparece como notificação; toque nela para ler tudo."
                : "Tira print da tela e pergunta num toque só."}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {pending && busy === null && (
        <PanelSection title="Respondendo">
          <PanelSectionRow>
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
              <Spinner style={{ height: 16, flexShrink: 0 }} />
              <span>{pending}</span>
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      <AlbumSection disabled={!idle} refreshKey={albumKey} />

      <PanelSection title="Perguntar">
        <PanelSectionRow>
          <TextField
            label="Sua pergunta"
            placeholder="Que chefe é esse e como venço?"
            value={question}
            disabled={!idle}
            onChange={(e) => setQuestion(e.target.value)}
          />
        </PanelSectionRow>

        {settings && (
          <PanelSectionRow>
            <DropdownItem
              label="Modelo"
              rgOptions={TIERS.map((tier) => ({
                data: tier,
                label: describeTier(tier, modelFor(tier)),
              }))}
              selectedOption={settings.chat_tier}
              disabled={!idle}
              onChange={(option) => onChatTier(option.data as Tier)}
            />
          </PanelSectionRow>
        )}

        <PanelSectionRow>
          <ButtonItem
            layout="below"
            disabled={!idle || question.trim().length === 0}
            onClick={onAsk}
          >
            {busy === "ask" ? (
              <Spinner style={{ height: 16, marginRight: 8 }} />
            ) : (
              <FaCommentDots style={{ marginRight: 8 }} />
            )}
            {history.length === 0 ? "Perguntar" : "Continuar a conversa"}
          </ButtonItem>
        </PanelSectionRow>

        {!screenshot && history.length === 0 && (
          <PanelSectionRow>
            <div style={{ fontSize: 12, opacity: 0.7 }}>
              Dá para perguntar sem print. Capture a tela antes se a pergunta for
              sobre o que aparece nela.
            </div>
          </PanelSectionRow>
        )}
      </PanelSection>

      {settings?.voice?.enabled !== false && (
        <PanelSection title="Voz">
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              disabled={!(idle || recording)}
              onClick={() => void onVoice()}
            >
              {busy === "voice" ? (
                <Spinner style={{ height: 16, marginRight: 8 }} />
              ) : recording ? (
                <FaStop style={{ marginRight: 8, color: "#ff6060" }} />
              ) : (
                <FaMicrophone style={{ marginRight: 8 }} />
              )}
              {busy === "voice" ? "Pensando…" : recording ? "Parar e perguntar" : "Falar a pergunta"}
            </ButtonItem>
          </PanelSectionRow>
          {recording && (
            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => void onCancelVoice()}>
                Cancelar gravação
              </ButtonItem>
            </PanelSectionRow>
          )}
          {heard && (
            <PanelSectionRow>
              <div style={{ fontSize: 12, opacity: 0.8 }}>Entendi: “{heard}”</div>
            </PanelSectionRow>
          )}
          {last?.spoken && (
            <PanelSectionRow>
              <ButtonItem layout="below" onClick={() => void api.voiceStopSpeaking().catch(() => {})}>
                <FaVolumeMute style={{ marginRight: 8 }} />
                Parar de falar
              </ButtonItem>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <div style={{ fontSize: 12, opacity: 0.7 }}>
              {settings?.voice?.hotkey
                ? "No jogo: segure L4 + R4, fale e solte. Ele olha a tela e responde em voz."
                : "Toque, fale e toque de novo para perguntar."}
            </div>
          </PanelSectionRow>
        </PanelSection>
      )}

      {settings?.memory_enabled !== false && runningGame() && (
        <PanelSection title="Meu personagem">
          <PanelSectionRow>
            <div style={{ fontSize: 12, whiteSpace: "pre-wrap", opacity: memory ? 0.95 : 0.6 }}>
              {memory ||
                "Nada salvo ainda. Conte sua build, nível e itens numa pergunta e ele guarda sozinho."}
            </div>
          </PanelSectionRow>
          {memoryNote && (
            <PanelSectionRow>
              <div style={{ fontSize: 11, opacity: 0.7 }}>{memoryNote}</div>
            </PanelSectionRow>
          )}
          <PanelSectionRow>
            <ButtonItem layout="below" disabled={!idle} onClick={() => openEditor("memoria")}>
              <FaUserEdit style={{ marginRight: 8 }} />
              Editar memória
            </ButtonItem>
          </PanelSectionRow>
          {memory && (
            <PanelSectionRow>
              <ButtonItem layout="below" disabled={!idle} onClick={onClearMemory}>
                Apagar memória deste jogo
              </ButtonItem>
            </PanelSectionRow>
          )}
        </PanelSection>
      )}

      {runningGame() && <ProjectSection disabled={!idle} />}

      {runningGame() && (
        <PanelSection title={`Conversas de ${runningGame()?.name ?? "este jogo"}`}>
          <ConversationsSection
            disabled={!idle}
            onOpened={(opened) => {
              setHistory(opened);
              setLast(null);
              setScreenshot(null);
            }}
          />
        </PanelSection>
      )}

      {error && (
        <PanelSection title="Erro">
          <PanelSectionRow>
            <div style={{ fontSize: 13, color: "#ff8080", whiteSpace: "pre-wrap" }}>
              {error}
            </div>
          </PanelSectionRow>
          <ReportButton />
        </PanelSection>
      )}

      {history.length > 0 && (
        <PanelSection title="Conversa">
          <PanelSectionRow>
            <Focusable>
              <div ref={conversationBox} style={{ maxHeight: 260, overflowY: "auto" }}>
                <Transcript turns={history.slice(-4)} compact />
              </div>
            </Focusable>
          </PanelSectionRow>

          {last && (
            <PanelSectionRow>
              <div style={{ fontSize: 11, opacity: 0.6 }}>
                {truncate(shortModelName(last.model) || last.provider, 34)}
                {formatUsage(last.usage) ? ` · ${formatUsage(last.usage)}` : ""}
              </div>
            </PanelSectionRow>
          )}

          <PanelSectionRow>
            <ButtonItem layout="below" onClick={openFullChat}>
              <FaExpand style={{ marginRight: 8 }} />
              Abrir conversa inteira
            </ButtonItem>
          </PanelSectionRow>

          <PanelSectionRow>
            <ButtonItem layout="below" disabled={!idle} onClick={onReset}>
              <FaTrash style={{ marginRight: 8 }} />
              Nova conversa
            </ButtonItem>
          </PanelSectionRow>
        </PanelSection>
      )}
    </>
  );
}
