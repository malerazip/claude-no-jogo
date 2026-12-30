import { useState } from "react";
import { ButtonItem, PanelSectionRow, Spinner } from "@decky/ui";
import { FaFileMedical } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError } from "../lib/format";
import { runningGame } from "../runningGame";

/** Saves the error report and says where it went. */
export function ReportButton() {
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  const save = async () => {
    setBusy(true);
    setResult(null);
    try {
      const saved = await api.saveReport(runningGame());
      setFailed(false);
      setResult(
        `Salvo em ${saved.path} (${saved.errors} erro${saved.errors === 1 ? "" : "s"} registrado${
          saved.errors === 1 ? "" : "s"
        }). Não tem chave nem login. No Modo Desktop, mande esse arquivo numa conversa com o Claude.`,
      );
    } catch (err) {
      setFailed(true);
      setResult(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={busy} onClick={() => void save()}>
          {busy ? (
            <Spinner style={{ height: 16, marginRight: 8 }} />
          ) : (
            <FaFileMedical style={{ marginRight: 8 }} />
          )}
          Salvar relatório de erro
        </ButtonItem>
      </PanelSectionRow>
      {result && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, color: failed ? "#ff8080" : "#8fd18f", wordBreak: "break-all" }}>
            {result}
          </div>
        </PanelSectionRow>
      )}
    </>
  );
}
