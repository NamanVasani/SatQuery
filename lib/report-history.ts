// Saved run history in the browser's IndexedDB. Each entry holds the complete
// downloadable report (including embedded PNG images) so it can be reopened
// after a refresh or restart. Data stays on this computer, in this browser.

export type SavedReport = {
  id: string;
  saved_at: string;
  place: string;
  mode: string;
  summary: string;
  report: Record<string, unknown>;
};

const DB_NAME = "satquery-history";
const STORE = "reports";
export const HISTORY_LIMIT = 30;

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "id" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error ?? new Error("History storage is unavailable"));
  });
}

async function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction(STORE, mode);
      const request = work(transaction.objectStore(STORE));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = () => reject(transaction.error ?? new Error("History storage failed"));
      transaction.onabort = () => reject(transaction.error ?? new Error("History storage was aborted"));
    });
  } finally {
    db.close();
  }
}

export async function listReports(): Promise<SavedReport[]> {
  const all = await run("readonly", (store) => store.getAll() as IDBRequest<SavedReport[]>);
  return all.sort((a, b) => b.saved_at.localeCompare(a.saved_at));
}

export const getReport = (id: string) =>
  run("readonly", (store) => store.get(id) as IDBRequest<SavedReport | undefined>);

export const deleteReport = (id: string) => run("readwrite", (store) => store.delete(id));

export async function saveReport(entry: SavedReport) {
  await run("readwrite", (store) => store.put(entry));
  // Keep the newest entries; images make each report several MB.
  const all = await listReports();
  await Promise.all(all.slice(HISTORY_LIMIT).map((old) => deleteReport(old.id)));
}
