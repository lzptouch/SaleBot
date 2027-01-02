const DB_NAME = "salebot-draft";
const STORE = "drafts";
const VERSION = 1;
const MAX_DRAFT_LENGTH = 4000;
export const DRAFT_TTL_MS = 7 * 24 * 60 * 60 * 1000;

type StoredDraft = { text: string; savedAt: number };

const memoryDrafts = new Map<string, StoredDraft>();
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

function parseStored(raw: unknown): StoredDraft | null {
  if (typeof raw === "string") return { text: raw, savedAt: Date.now() };
  if (!raw || typeof raw !== "object") return null;
  const record = raw as Partial<StoredDraft>;
  if (typeof record.text !== "string" || typeof record.savedAt !== "number") return null;
  return { text: record.text, savedAt: record.savedAt };
}

function isExpired(draft: StoredDraft, now = Date.now()): boolean {
  return !Number.isFinite(draft.savedAt) || now - draft.savedAt > DRAFT_TTL_MS;
}

function isLegacyKey(key: string): boolean {
  return (key.startsWith("sales:") || key.startsWith("service:")) && !key.startsWith("user:");
}

function readMemory(key: string): StoredDraft | null {
  return memoryDrafts.get(key) ?? null;
}

async function readStored(key: string): Promise<StoredDraft | null> {
  const db = await openDb();
  if (!db) return readMemory(key);
  return new Promise<StoredDraft | null>((resolve) => {
    const tx = db.transaction(STORE, "readonly");
    const req = tx.objectStore(STORE).get(key);
    req.onsuccess = () => {
      const parsed = parseStored(req.result);
      if (parsed) memoryDrafts.set(key, parsed);
      resolve(parsed);
    };
    req.onerror = () => resolve(readMemory(key));
  });
}

async function writeStored(key: string, draft: StoredDraft): Promise<void> {
  memoryDrafts.set(key, draft);
  const db = await openDb();
  if (!db) return;
  await new Promise<void>((resolve) => {
    const tx = db.transaction(STORE, "readwrite");
    tx.objectStore(STORE).put(draft, key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => resolve();
  });
}

async function removeStored(key: string): Promise<void> {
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

export async function saveDraft(key: string, text: string): Promise<void> {
  if (!key) return;
  if (!text) {
    await clearDraft(key);
    return;
  }
  await writeStored(key, { text: text.slice(0, MAX_DRAFT_LENGTH), savedAt: Date.now() });
}

export async function loadDraft(key: string): Promise<string> {
  if (!key) return "";
  const stored = await readStored(key);
  if (!stored) return "";
  if (isExpired(stored)) {
    await removeStored(key);
    return "";
  }
  return stored.text;
}

export async function clearDraft(key: string): Promise<void> {
  if (!key) return;
  await removeStored(key);
}

export async function listDraftKeys(prefix = ""): Promise<string[]> {
  const keys = new Set<string>();
  for (const key of memoryDrafts.keys()) {
    if (!prefix || key.startsWith(prefix)) keys.add(key);
  }
  const db = await openDb();
  if (db) {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(STORE, "readonly");
      const req = tx.objectStore(STORE).getAllKeys();
      req.onsuccess = () => {
        for (const key of req.result ?? []) {
          const text = String(key);
          if (!prefix || text.startsWith(prefix)) keys.add(text);
        }
        resolve();
      };
      req.onerror = () => resolve();
    });
  }
  return [...keys];
}

export async function deleteDraftsByPrefix(prefix: string): Promise<number> {
  if (!prefix) return 0;
  const keys = await listDraftKeys(prefix);
  for (const key of keys) {
    memoryDrafts.delete(key);
  }
  const db = await openDb();
  if (db && keys.length) {
    await new Promise<void>((resolve) => {
      const tx = db.transaction(STORE, "readwrite");
      const store = tx.objectStore(STORE);
      for (const key of keys) store.delete(key);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    });
  }
  return keys.length;
}

/** 清理过期草稿与升级前无账号命名空间的旧键（旧客服草稿无法可靠映射账号，统一清理）。 */
export async function sweepDrafts(now = Date.now()): Promise<number> {
  let removed = 0;
  for (const [key, draft] of [...memoryDrafts.entries()]) {
    if (isLegacyKey(key) || isExpired(draft, now)) {
      memoryDrafts.delete(key);
      removed += 1;
    }
  }
  const db = await openDb();
  if (!db) return removed;
  await new Promise<void>((resolve) => {
    const tx = db.transaction(STORE, "readwrite");
    const store = tx.objectStore(STORE);
    const req = store.openCursor();
    req.onsuccess = () => {
      const cursor = req.result;
      if (!cursor) return;
      const key = String(cursor.key);
      const stored = parseStored(cursor.value);
      if (isLegacyKey(key) || !stored || isExpired(stored, now)) {
        cursor.delete();
        removed += 1;
      }
      cursor.continue();
    };
    tx.oncomplete = () => resolve();
    tx.onerror = () => resolve();
  });
  return removed;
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
