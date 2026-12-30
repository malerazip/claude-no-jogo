import { useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow, Spinner } from "@decky/ui";
import { FaDownload, FaSync } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError } from "../lib/format";
import type { UpdateCheck } from "../types";

/** Current version, and a one-tap update when a newer ZIP is in Downloads
 *  (or announced by the update link). */
export function UpdateSection() {
  const [check, setCheck] = useState<UpdateCheck | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const look = async () => {
    setBusy(true);
    setNote(null);
    try {
      const result = await api.checkUpdate();
      setCheck(result);
      if (!result.update) setNote("Você já está na versão mais nova que encontrei.");
    } catch (err) {
      setNote(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    api.checkUpdate().then(setCheck).catch(() => {});
  }, []);

  const install = async () => {
    if (!check?.update) return;
    try {
      await api.installUpdate(check.update);
      setNote("Confirme na janela do Decky. O plugin reinicia sozinho; suas configurações, projetos e downloads continuam.");
    } catch (err) {
      setNote(String(err instanceof Error ? err.message : err));
    }
  };

  return (
    <PanelSection title="Atualizações">
      <PanelSectionRow>
        <div style={{ fontSize: 12, opacity: 0.8 }}>Versão instalada: {check?.current ?? "…"}</div>
      </PanelSectionRow>
      {check?.update && (
        <PanelSectionRow>
          <ButtonItem layout="below" onClick={() => void install()}>
            <FaDownload style={{ marginRight: 8 }} />
            Atualizar para {check.update.version}
          </ButtonItem>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={() => void look()}>
          {busy ? <Spinner style={{ height: 16, marginRight: 8 }} /> : <FaSync style={{ marginRight: 8 }} />}
          Procurar atualização
        </ButtonItem>
      </PanelSectionRow>
      <PanelSectionRow>
        <div style={{ fontSize: 11, opacity: 0.6 }}>
          Ele procura versões novas no GitHub (malerazip/claude-no-jogo) e na pasta Downloads, e avisa
          sozinho quando o plugin abre.
        </div>
      </PanelSectionRow>
      {note && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.85 }}>{note}</div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
