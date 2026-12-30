import { useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { FaEdit, FaFolderOpen, FaHistory } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError, formatBytes, tierLabel, truncate } from "../lib/format";
import { runningGame } from "../runningGame";
import type { ConversationList, ProjectInfo, Turn } from "../types";
import { openEditor } from "./EditorPage";
import { PobSection } from "./PobSection";

/** "Projeto deste jogo": the game's own rules, files, sites and model. */
export function ProjectSection({ disabled }: { disabled: boolean }) {
  const [project, setProject] = useState<ProjectInfo | null>(null);
  const [showAll, setShowAll] = useState(false);

  useEffect(() => {
    api.getProject(runningGame()).then(setProject).catch(() => setProject(null));
  }, []);

  if (!project?.path) return null;
  const instructions = project.instructions ?? "";

  return (
    <PanelSection title="Projeto deste jogo">
      <PanelSectionRow>
        <div style={{ fontSize: 12, whiteSpace: "pre-wrap", opacity: instructions ? 0.95 : 0.6 }}>
          {instructions
            ? showAll
              ? instructions
              : truncate(instructions, 280)
            : "Sem instruções ainda. Escreva as regras deste jogo (build, o que evitar, como quer as respostas)."}
        </div>
      </PanelSectionRow>
      {instructions.length > 280 && (
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => setShowAll(!showAll)}>
            {showAll ? "Mostrar menos" : "Ler tudo"}
          </ButtonItem>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={disabled} onClick={() => openEditor("instrucoes")}>
          <FaEdit style={{ marginRight: 8 }} />
          Editar instruções
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ fontSize: 12, opacity: 0.8, lineHeight: 1.5 }}>
          {(project.files ?? []).length > 0 ? (
            <>
              Arquivos que ele consulta:
              {(project.files ?? []).map((file) => (
                <div key={file.name}>
                  • {file.name} ({formatBytes(file.size)})
                </div>
              ))}
            </>
          ) : (
            "Nenhum arquivo de referência ainda."
          )}
          {(project.sites ?? []).length > 0 && (
            <div style={{ marginTop: 4 }}>Sites preferidos: {(project.sites ?? []).join(", ")}</div>
          )}
          {project.tier && <div>Modelo padrão: {tierLabel(project.tier)}</div>}
        </div>
      </PanelSectionRow>
      {project.pob2 && <PobSection project={project} onProject={setProject} disabled={disabled} />}
      <PanelSectionRow>
        <div style={{ fontSize: 11, opacity: 0.6 }}>
          <FaFolderOpen style={{ marginRight: 6 }} />
          Pasta no Modo Desktop: {project.path}. Coloque guias e prints em "arquivos".
        </div>
      </PanelSectionRow>
    </PanelSection>
  );
}

/** Earlier conversations about this game, to reopen one. */
export function ConversationsSection({
  disabled,
  onOpened,
}: {
  disabled: boolean;
  onOpened: (history: Turn[]) => void;
}) {
  const [list, setList] = useState<ConversationList | null>(null);
  const [error, setError] = useState<string | null>(null);

  const toggle = async () => {
    if (list) {
      setList(null);
      return;
    }
    try {
      setList(await api.listConversations());
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    }
  };

  const open = async (id: string) => {
    try {
      const opened = await api.openConversation(id);
      onOpened(opened.history);
      setList(await api.listConversations());
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    }
  };

  return (
    <>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={disabled} onClick={() => void toggle()}>
          <FaHistory style={{ marginRight: 8 }} />
          {list ? "Esconder conversas anteriores" : "Conversas anteriores"}
        </ButtonItem>
      </PanelSectionRow>
      {list && list.conversations.length === 0 && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.7 }}>Nenhuma conversa salva neste jogo ainda.</div>
        </PanelSectionRow>
      )}
      {list?.conversations.map((item) => (
        <PanelSectionRow key={item.id}>
          <ButtonItem
            layout="below"
            disabled={disabled || item.id === list.current}
            onClick={() => void open(item.id)}
          >
            <div style={{ textAlign: "left", width: "100%" }}>
              <div style={{ fontSize: 13 }}>{item.title}</div>
              <div style={{ fontSize: 11, opacity: 0.6 }}>
                {new Date(item.updated * 1000).toLocaleString("pt-BR", {
                  day: "2-digit",
                  month: "2-digit",
                  hour: "2-digit",
                  minute: "2-digit",
                })}{" "}
                · {item.turns} mensagens{item.id === list.current ? " · aberta" : ""}
              </div>
            </div>
          </ButtonItem>
        </PanelSectionRow>
      ))}
      {error && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, color: "#ff8080" }}>{error}</div>
        </PanelSectionRow>
      )}
    </>
  );
}
