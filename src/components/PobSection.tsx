import { useEffect, useState } from "react";
import { ButtonItem, PanelSectionRow, TextField } from "@decky/ui";
import { FaCalculator, FaLink, FaPlug } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError } from "../lib/format";
import { runningGame } from "../runningGame";
import type { PobStatus, ProjectInfo } from "../types";

/** Path of Building 2 for this game: install, test, and the build link. */
export function PobSection({
  project,
  onProject,
  disabled,
}: {
  project: ProjectInfo;
  onProject: (project: ProjectInfo) => void;
  disabled: boolean;
}) {
  const [status, setStatus] = useState<PobStatus | null>(null);
  const [link, setLink] = useState(project.build_pob ?? "");
  const [note, setNote] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const load = async () => {
      try {
        const next = await api.pobStatus();
        if (cancelled) return;
        setStatus(next);
        if (next.job.running) timer = setTimeout(load, 1500);
      } catch {
        /* shown as not installed */
      }
    };
    void load();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [status?.job.running]);

  const say = (text: string, bad = false) => {
    setNote(text);
    setFailed(bad);
  };
  const fail = (err: unknown) => say(err instanceof ApiError ? describeError(err) : String(err), true);

  const install = async () => {
    try {
      const job = await api.pobInstall();
      setStatus({ installed: false, root: status?.root ?? "", job });
    } catch (err) {
      fail(err);
    }
  };

  const check = async () => {
    say("Testando… pode levar até um minuto.");
    try {
      const result = await api.pobCheck();
      say(`Conectado: ${result.tools} ferramentas do PoB2 disponíveis.`);
    } catch (err) {
      fail(err);
    }
  };

  const saveLink = async () => {
    try {
      onProject(await api.setProjectBuild(runningGame(), link.trim()));
      say(link.trim() ? "Link da build salvo." : "Link removido.");
    } catch (err) {
      fail(err);
    }
  };

  const job = status?.job;
  return (
    <>
      <PanelSectionRow>
        <div style={{ fontSize: 13, fontWeight: 500, marginTop: 6 }}>
          <FaCalculator style={{ marginRight: 6 }} />
          Path of Building 2
        </div>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ fontSize: 12, opacity: 0.8 }}>
          {job?.running
            ? `${job.step}… ${job.progress}%`
            : status?.installed
              ? "Instalado. O Claude calcula DPS, vida e resistências pelo PoB2 antes de recomendar."
              : "Não instalado. Baixa uns 600 MB uma vez (PoB2, servidor e Python)."}
        </div>
      </PanelSectionRow>
      {job?.error && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, color: "#ff8080" }}>{job.error}</div>
        </PanelSectionRow>
      )}
      {!status?.installed && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={disabled || job?.running} onClick={() => void install()}>
            <FaPlug style={{ marginRight: 8 }} />
            {job?.running ? "Instalando…" : "Instalar Path of Building 2"}
          </ButtonItem>
        </PanelSectionRow>
      )}
      {status?.installed && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={disabled} onClick={() => void check()}>
            Testar conexão
          </ButtonItem>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <TextField
          label="Link da sua build (pobb.in)"
          placeholder="https://pobb.in/…"
          value={link}
          onChange={(e) => setLink(e.target.value)}
        />
      </PanelSectionRow>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={disabled} onClick={() => void saveLink()}>
          <FaLink style={{ marginRight: 8 }} />
          Salvar link da build
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ fontSize: 11, opacity: 0.6 }}>
          No PC: abra sua build no Path of Building 2 → Share (Compartilhar) → pobb.in → copie o link.
          Quando atualizar a build no PC, gere um link novo e salve aqui.
        </div>
      </PanelSectionRow>
      {note && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, color: failed ? "#ff8080" : "#8fd18f" }}>{note}</div>
        </PanelSectionRow>
      )}
    </>
  );
}
