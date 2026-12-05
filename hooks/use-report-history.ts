"use client";
// Browser-local history of completed analyses (IndexedDB via lib/report-history).
import { useEffect, useState } from "react";
import { deleteReport, getReport, listReports, saveReport, type SavedReport } from "@/lib/report-history";

export function useReportHistory() {
  const [history, setHistory] = useState<SavedReport[]>([]);
  const [historyStorageError, setHistoryStorageError] = useState("");

  const refreshHistory = () =>
    listReports()
      .then(setHistory)
      .catch(() =>
        setHistoryStorageError("Saved history is unavailable in this browser (private window or blocked storage)."),
      );

  useEffect(() => {
    void refreshHistory();
  }, []);

  async function save(entry: SavedReport) {
    try {
      await saveReport(entry);
      await refreshHistory();
    } catch {
      setHistoryStorageError("This result could not be saved to history. Download the JSON report to keep it.");
    }
  }

  async function removeSavedReport(id: string) {
    await deleteReport(id).catch(() => undefined);
    await refreshHistory();
  }

  async function downloadSavedReport(id: string) {
    const saved = await getReport(id);
    if (!saved) return;
    downloadJson(saved.report, `satquery-${saved.mode}-${saved.saved_at.slice(0, 19).replace(/:/g, "")}.json`);
  }

  return { history, historyStorageError, save, getReport, removeSavedReport, downloadSavedReport };
}

export function downloadJson(data: unknown, filename: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
