const DB_NAME = "salebot-draft";
const STORE = "drafts";
const VERSION = 1;

const memoryDrafts = new Map<string, string>();
let dbPromise: Promise<IDBDatabase | null> | null = null;

function openDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === "undefined") return Promise.resolve(null);
  if (dbPromise) return dbPromise;
  dbPromise = new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE)) db.createObjectStore(STORE);
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
      req.onblocked = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return dbPromise;
}

export async function saveDraft(key: string, text: string): Promise<void> {
  if (!key) return;
  memoryDrafts.set(key, text);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).put(text, key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => resolve();
  });
}

export async function loadDraft(key: string): Promise<string> {
  if (!key) return "";
  const db = await openDb();
  if (!db) return memoryDrafts.get(key) ?? "";
  return new Promise<string>((resolve) => {
    const tx = db.transaction(STORE, "readonly");
    const req = tx.objectStore(STORE).get(key);
    req.onsuccess = () => {
      const value = typeof req.result === "string" ? req.result : memoryDrafts.get(key) ?? "";
      memoryDrafts.set(key, value);
      resolve(value);
    };
    req.onerror = () => resolve(memoryDrafts.get(key) ?? "");
  });
}

export async function clearDraft(key: string): Promise<void> {
  memoryDrafts.delete(key);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).delete(key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => resolve();
  });
}

export function debounce<T extends (...args: never[]) => void>(fn: T, ms = 300) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  const debounced = (...args: Parameters<T>) => {
    if (timer !== null) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn(...args);
    }, ms);
  };
  debounced.cancel = () => {
    if (timer !== null) clearTimeout(timer);
    timer = null;
  };
  return debounced;
}

/** 供输入框使用的草稿绑定：切会话自动加载，编辑 300ms 防抖落盘，发送后清除。 */
export function createDraftBinding(
  onLoad: (text: string) => void,
  delayMs = 300,
  loadFn: (key: string) => Promise<string> = loadDraft,
) {
  let currentKey = "";
  let editVersion = 0;
  const writer = debounce((key: string, text: string) => {
    void saveDraft(key, text);
  }, delayMs);
  return {
    switchKey(key: string) {
      currentKey = key;
      const requestedVersion = editVersion;
      writer.cancel();
      void loadFn(key).then((text) => {
        if (currentKey === key && editVersion === requestedVersion) onLoad(text);
      });
    },
    update(text: string) {
      editVersion += 1;
      if (currentKey) writer(currentKey, text);
    },
    clear() {
      editVersion += 1;
      if (currentKey) {
        writer.cancel();
        void clearDraft(currentKey);
      }
    },
    dispose() {
      writer.cancel();
    },
  };
}
