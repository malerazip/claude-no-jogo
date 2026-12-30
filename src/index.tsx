import { useState } from "react";
import { definePlugin, toaster, routerHook } from "@decky/api";
import { ButtonItem, PanelSection, PanelSectionRow, staticClasses } from "@decky/ui";
import { FaGamepad } from "react-icons/fa";

import { api } from "./api";
import { setVoiceHotkey } from "./voiceHotkey";
import { startGameWatcher, stopGameWatcher } from "./gameWatcher";

import { ChatPage } from "./components/ChatPage";
import { ChatPanel } from "./components/ChatPanel";
import { SettingsPanel } from "./components/SettingsPanel";
import { CHAT_ROUTE, EDITOR_ROUTE } from "./routes";
import { EditorPage } from "./components/EditorPage";

type Tab = "chat" | "settings";

function Content() {
  const [tab, setTab] = useState<Tab>("chat");

  return (
    <>
      <PanelSection>
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() => setTab(tab === "chat" ? "settings" : "chat")}
          >
            {tab === "chat" ? "Configurações" : "Voltar para a conversa"}
          </ButtonItem>
        </PanelSectionRow>
      </PanelSection>

      {tab === "chat" ? <ChatPanel /> : <SettingsPanel />}
    </>
  );
}

export default definePlugin(() => {
  routerHook.addRoute(CHAT_ROUTE, ChatPage, { exact: true });
  routerHook.addRoute(EDITOR_ROUTE, EditorPage, { exact: true });
  startGameWatcher();
  // Say so when a newer version is waiting in Downloads.
  api
    .checkUpdate()
    .then((check) => {
      if (check.update) {
        toaster.toast({
          title: `Claude no Jogo ${check.update.version} disponível`,
          body: "Abra Configurações → Atualizações para instalar.",
          duration: 8000,
        });
      }
    })
    .catch(() => {});
  api
    .getSettings()
    .then((settings) => setVoiceHotkey(Boolean(settings.voice?.enabled && settings.voice?.hotkey)))
    .catch(() => {});

  return {
    name: "Claude no Jogo",
    titleView: <div className={staticClasses.Title}>Claude no Jogo</div>,
    content: <Content />,
    icon: <FaGamepad />,
    onDismount() {
      setVoiceHotkey(false);
      stopGameWatcher();
      routerHook.removeRoute(CHAT_ROUTE);
      routerHook.removeRoute(EDITOR_ROUTE);
    },
  };
});
