/** Typed wrappers around the Python backend's callables.
 *
 * The backend never rejects -- it resolves to an `Envelope`. `unwrap` turns a
 * failed envelope into a thrown `ApiError` so callers can use plain
 * try/catch instead of checking `ok` at every site.
 */

import { callable } from "@decky/api";
import type {
  AskResult,
  BackendError,
  CaptureDiagnostics,
  CharacterMemory,
  ConversationList,
  ProjectInfo,
  AlbumState,
  UpdateCheck,
  PobStatus,
  SyncResult,
  VoiceStatus,
  Envelope,
  HistoryState,
  LocalStatus,
  PluginSettings,
  Screenshot,
  ClaudeCodeJob,
  ClaudeCodeStatus,
  GameInfo,
  SettingsPatch,
  Tier,
  Turn,
} from "./types";

export class ApiError extends Error {
  readonly code: string;
  readonly detail: string | null;
  readonly status: number | null;
  readonly retryable: boolean;

  constructor(error: BackendError) {
    super(error.message);
    this.name = "ApiError";
    this.code = error.code;
    this.detail = error.detail ?? null;
    this.status = error.status ?? null;
    this.retryable = Boolean(error.retryable);
  }
}

async function unwrap<T>(promise: Promise<Envelope<T>>): Promise<T> {
  const envelope = await promise;
  if (!envelope || typeof envelope !== "object") {
    throw new ApiError({
      code: "internal",
      message: "The plugin backend returned nothing. Check the Decky logs.",
    });
  }
  if (!envelope.ok) throw new ApiError(envelope.error);
  return envelope.data;
}

// -- raw callables (names must match the Python method names) --------------

const _getSettings = callable<[], Envelope<PluginSettings>>("get_settings");
const _updateSettings = callable<[patch: SettingsPatch], Envelope<PluginSettings>>(
  "update_settings",
);
const _resetSettings = callable<[], Envelope<PluginSettings>>("reset_settings");
const _takeScreenshot = callable<[], Envelope<Screenshot>>("take_screenshot");
const _captureDiagnostics = callable<[], Envelope<CaptureDiagnostics>>(
  "capture_diagnostics",
);
const _ask = callable<
  [question: string, tier: Tier | null, game: GameInfo | null, lookup: boolean | null],
  Envelope<AskResult>
>("ask");
const _captureAndAsk = callable<
  [question: string, tier: Tier | null, game: GameInfo | null, lookup: boolean | null],
  Envelope<AskResult>
>("capture_and_ask");
const _claudeCodeStatus = callable<[], Envelope<ClaudeCodeStatus>>("claude_code_status");
const _claudeCodeInstall = callable<[], Envelope<ClaudeCodeJob>>("claude_code_install");
const _claudeCodeLogin = callable<[], Envelope<ClaudeCodeJob>>("claude_code_login");
const _claudeCodeLoginCancel = callable<[], Envelope<ClaudeCodeJob>>(
  "claude_code_login_cancel",
);
const _getHistory = callable<[], Envelope<HistoryState>>("get_history");
const _resetChat = callable<[], Envelope<{ history: Turn[] }>>("reset_chat");
const _testProvider = callable<
  [tier: Tier | null],
  Envelope<{ provider: string; model: string; reply: string }>
>("test_provider");
const _localStatus = callable<[], Envelope<LocalStatus>>("local_status");
const _localStart = callable<[], Envelope<LocalStatus>>("local_start");
const _localStop = callable<[], Envelope<LocalStatus>>("local_stop");
const _listOllamaModels = callable<[], Envelope<{ models: string[] }>>(
  "list_ollama_models",
);

const _getMemory = callable<[game: GameInfo | null], Envelope<CharacterMemory>>("get_memory");
const _setMemory = callable<[game: GameInfo | null, text: string], Envelope<CharacterMemory>>(
  "set_memory",
);
const _clearMemory = callable<[game: GameInfo | null], Envelope<CharacterMemory>>("clear_memory");
const _voiceStatus = callable<[], Envelope<VoiceStatus>>("voice_status");
const _voiceInstall = callable<[], Envelope<VoiceStatus["job"]>>("voice_install");
const _voiceStart = callable<[], Envelope<{ recording: boolean }>>("voice_start");
const _voiceCancel = callable<[], Envelope<{ recording: boolean }>>("voice_cancel");
const _voiceStopAndAsk = callable<
  [game: GameInfo | null, capture: boolean, tier: Tier | null],
  Envelope<AskResult>
>("voice_stop_and_ask");
const _pobStatus = callable<[], Envelope<PobStatus>>("pob_status");
const _pobInstall = callable<[], Envelope<PobStatus["job"]>>("pob_install");
const _pobCheck = callable<[], Envelope<{ ok: boolean; tools: number; names: string[] }>>("pob_check");
const _setProjectBuild = callable<[game: GameInfo | null, link: string], Envelope<ProjectInfo>>(
  "set_project_build",
);
const _albumState = callable<[], Envelope<AlbumState>>("album_state");
const _albumRemove = callable<[path: string], Envelope<AlbumState>>("album_remove");
const _albumClear = callable<[], Envelope<AlbumState>>("album_clear");
const _albumAddCapture = callable<[], Envelope<AlbumState>>("album_add_capture");
const _checkUpdate = callable<[], Envelope<UpdateCheck>>("check_update");
const _saveReport = callable<[game: GameInfo | null], Envelope<{ path: string; size: number; errors: number }>>(
  "save_report",
);
const _voiceTranscribe = callable<[], Envelope<{ text: string }>>("voice_transcribe");
const _voiceSpeak = callable<[text: string], Envelope<{ spoken: boolean }>>("voice_speak");
const _voiceStopSpeaking = callable<[], Envelope<{ speaking: boolean }>>("voice_stop_speaking");

const _syncGame = callable<[game: GameInfo | null], Envelope<SyncResult>>("sync_game");
const _listConversations = callable<[], Envelope<ConversationList>>("list_conversations");
const _openConversation = callable<[id: string], Envelope<{ history: Turn[]; current: string }>>(
  "open_conversation",
);
const _getProject = callable<[game: GameInfo | null], Envelope<ProjectInfo>>("get_project");
const _setProjectInstructions = callable<[game: GameInfo | null, text: string], Envelope<ProjectInfo>>(
  "set_project_instructions",
);

// -- public API -------------------------------------------------------------

export const api = {
  getSettings: () => unwrap(_getSettings()),
  updateSettings: (patch: SettingsPatch) => unwrap(_updateSettings(patch)),
  resetSettings: () => unwrap(_resetSettings()),
  takeScreenshot: () => unwrap(_takeScreenshot()),
  captureDiagnostics: () => unwrap(_captureDiagnostics()),
  /** `tier` omitted means the typed-question level from settings. `game` is
   *  the running game, sent as context. */
  ask: (question: string, tier?: Tier, game?: GameInfo | null) =>
    unwrap(_ask(question, tier ?? null, game ?? null, null)),
  /** `lookup: false` skips guide lookups for this question. */
  captureAndAsk: (question: string, tier?: Tier, game?: GameInfo | null, lookup?: boolean) =>
    unwrap(_captureAndAsk(question, tier ?? null, game ?? null, lookup ?? null)),
  claudeCodeStatus: () => unwrap(_claudeCodeStatus()),
  claudeCodeInstall: () => unwrap(_claudeCodeInstall()),
  claudeCodeLogin: () => unwrap(_claudeCodeLogin()),
  claudeCodeLoginCancel: () => unwrap(_claudeCodeLoginCancel()),
  getHistory: () => unwrap(_getHistory()),
  resetChat: () => unwrap(_resetChat()),
  testProvider: (tier?: Tier) => unwrap(_testProvider(tier ?? null)),
  listOllamaModels: () => unwrap(_listOllamaModels()),
  localStatus: () => unwrap(_localStatus()),
  localStart: () => unwrap(_localStart()),
  localStop: () => unwrap(_localStop()),
  getMemory: (game: GameInfo | null) => unwrap(_getMemory(game)),
  setMemory: (game: GameInfo | null, text: string) => unwrap(_setMemory(game, text)),
  clearMemory: (game: GameInfo | null) => unwrap(_clearMemory(game)),
  voiceStatus: () => unwrap(_voiceStatus()),
  voiceInstall: () => unwrap(_voiceInstall()),
  voiceStart: () => unwrap(_voiceStart()),
  voiceCancel: () => unwrap(_voiceCancel()),
  /** `capture` grabs the current frame first (the in-game shortcut). */
  voiceStopAndAsk: (game: GameInfo | null, capture: boolean, tier?: Tier) =>
    unwrap(_voiceStopAndAsk(game, capture, tier ?? null)),
  /** Stop recording and return what was said, without asking anything. */
  voiceTranscribe: () => unwrap(_voiceTranscribe()),
  /** Write ~/ClaudeNoJogo/relatorio-de-erro.txt (no keys, no login). */
  saveReport: (game: GameInfo | null) => unwrap(_saveReport(game)),
  pobStatus: () => unwrap(_pobStatus()),
  albumState: () => unwrap(_albumState()),
  albumRemove: (path: string) => unwrap(_albumRemove(path)),
  albumClear: () => unwrap(_albumClear()),
  /** Capture the current frame into the prints for the next question. */
  albumAddCapture: () => unwrap(_albumAddCapture()),
  checkUpdate: () => unwrap(_checkUpdate()),
  /** Hand the new version to Decky, which asks to confirm and checks the SHA-256. */
  installUpdate: async (update: NonNullable<UpdateCheck["update"]>) => {
    const backend = (window as any).DeckyBackend;
    if (!backend?.call) throw new Error("Esta versão do Decky não permite atualizar por aqui.");
    await backend.call("utilities/install_plugin", update.artifact, "Claude no Jogo", update.version, update.sha256, 2);
  },
  pobInstall: () => unwrap(_pobInstall()),
  /** Start the PoB2 server once and count its tools. */
  pobCheck: () => unwrap(_pobCheck()),
  setProjectBuild: (game: GameInfo | null, link: string) => unwrap(_setProjectBuild(game, link)),
  voiceSpeak: (text: string) => unwrap(_voiceSpeak(text)),
  voiceStopSpeaking: () => unwrap(_voiceStopSpeaking()),
  /** Switch to the running game's conversation (resumes the saved one). */
  syncGame: (game: GameInfo | null) => unwrap(_syncGame(game)),
  listConversations: () => unwrap(_listConversations()),
  openConversation: (id: string) => unwrap(_openConversation(id)),
  getProject: (game: GameInfo | null) => unwrap(_getProject(game)),
  setProjectInstructions: (game: GameInfo | null, text: string) =>
    unwrap(_setProjectInstructions(game, text)),
};
