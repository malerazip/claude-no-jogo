import { useEffect, useState } from "react";
import { ButtonItem, PanelSection, PanelSectionRow } from "@decky/ui";
import { FaDownload } from "react-icons/fa";

import { api } from "../api";
import type { UpdateCheck } from "../types";

/** At the top of the panel, only when a newer version exists: one tap updates. */
export function UpdateBanner() {
  const [update, setUpdate] = useState<UpdateCheck["update"]>(null);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    api
      .checkUpdate()
      .then((check) => setUpdate(check.update))
      .catch(() => {});
  }, []);

  if (!update) return null;
  const install = async () => {
    try {
      await api.installUpdate(update);
      setNote("Confirme na janela do Decky. O plugin reinicia sozinho e seus dados continuam.");
    } catch (err) {
      setNote(String(err instanceof Error ? err.message : err));
    }
  };

  return (
    <PanelSection title="Versão nova disponível">
      <PanelSectionRow>
        <ButtonItem layout="below" onClick={() => void install()}>
          <FaDownload style={{ marginRight: 8 }} />
          Atualizar para {update.version}
        </ButtonItem>
      </PanelSectionRow>
      {note && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.85 }}>{note}</div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
