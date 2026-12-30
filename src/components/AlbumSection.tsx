import { useEffect, useState } from "react";
import { ButtonItem, DialogButton, Focusable, PanelSection, PanelSectionRow, Spinner } from "@decky/ui";
import { FaCamera, FaSteam, FaTimes, FaTrash } from "react-icons/fa";

import { ApiError, api } from "../api";
import { describeError } from "../lib/format";
import type { AlbumState } from "../types";

/** The prints that go with the next question. Steam screenshots
 *  (Steam + R1) taken since the last question join on their own. */
export function AlbumSection({ disabled, refreshKey }: { disabled: boolean; refreshKey: number }) {
  const [album, setAlbum] = useState<AlbumState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = async (work: () => Promise<AlbumState>) => {
    setBusy(true);
    setError(null);
    try {
      setAlbum(await work());
    } catch (err) {
      setError(err instanceof ApiError ? describeError(err) : String(err));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    void run(() => api.albumState());
  }, [refreshKey]);

  const items = album?.items ?? [];
  return (
    <PanelSection title={`Prints desta pergunta (${items.length}/${album?.max ?? 8})`}>
      {items.length === 0 ? (
        <PanelSectionRow>
          <div style={{ fontSize: 12, opacity: 0.7 }}>
            No jogo, tire prints com Steam + R1 (um por item, tela ou menu). Eles entram aqui sozinhos e vão
            todos juntos na próxima pergunta, digitada, falada ou rápida.
          </div>
        </PanelSectionRow>
      ) : (
        <PanelSectionRow>
          <Focusable style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 6 }}>
            {items.map((item, index) => (
              <div key={item.path} style={{ position: "relative" }}>
                {item.preview ? (
                  <img
                    src={item.preview}
                    alt={`Print ${index + 1}`}
                    style={{ width: "100%", borderRadius: 4, display: "block" }}
                  />
                ) : (
                  <div style={{ fontSize: 11, padding: 8, background: "#ffffff14", borderRadius: 4 }}>
                    Print {index + 1}
                  </div>
                )}
                <div style={{ fontSize: 10, opacity: 0.7, marginTop: 2 }}>
                  {index + 1}. {item.source === "steam" ? <FaSteam /> : <FaCamera />}{" "}
                  {new Date(item.time * 1000).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}
                </div>
                <DialogButton
                  style={{ position: "absolute", top: 2, right: 2, minWidth: 0, width: 28, height: 28, padding: 0 }}
                  disabled={disabled || busy}
                  onClick={() => void run(() => api.albumRemove(item.path))}
                >
                  <FaTimes />
                </DialogButton>
              </div>
            ))}
          </Focusable>
        </PanelSectionRow>
      )}
      <PanelSectionRow>
        <ButtonItem layout="below" disabled={disabled || busy} onClick={() => void run(() => api.albumAddCapture())}>
          {busy ? <Spinner style={{ height: 16, marginRight: 8 }} /> : <FaCamera style={{ marginRight: 8 }} />}
          Adicionar print da tela agora
        </ButtonItem>
      </PanelSectionRow>
      {items.length > 0 && (
        <PanelSectionRow>
          <ButtonItem layout="below" disabled={disabled || busy} onClick={() => void run(() => api.albumClear())}>
            <FaTrash style={{ marginRight: 8 }} />
            Tirar todos os prints
          </ButtonItem>
        </PanelSectionRow>
      )}
      {error && (
        <PanelSectionRow>
          <div style={{ fontSize: 12, color: "#ff8080" }}>{error}</div>
        </PanelSectionRow>
      )}
    </PanelSection>
  );
}
