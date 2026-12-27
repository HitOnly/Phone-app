// Everything lives in IndexedDB on this device: cases and settings.

const DB_NAME = "bodycam-requester";
let dbPromise;

function open() {
  dbPromise ??= new Promise((resolve, reject) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => {
      request.result.createObjectStore("cases", { keyPath: "videoId" });
      request.result.createObjectStore("kv");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
  return dbPromise;
}

async function run(store, mode, fn) {
  const db = await open();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(store, mode);
    const result = fn(tx.objectStore(store));
    tx.oncomplete = () => resolve(result?.result);
    tx.onerror = () => reject(tx.error);
    tx.onabort = () => reject(tx.error);
  });
}

export const loadCases = () => run("cases", "readonly", (s) => s.getAll());
export const saveCase = (record) => run("cases", "readwrite", (s) => s.put(record));
export const deleteCase = (videoId) => run("cases", "readwrite", (s) => s.delete(videoId));
export const saveCases = (records) =>
  run("cases", "readwrite", (s) => {
    records.forEach((record) => s.put(record));
  });
export const loadSetting = (key) => run("kv", "readonly", (s) => s.get(key));
export const saveSetting = (key, value) => run("kv", "readwrite", (s) => s.put(value, key));

// Ask the browser not to evict our data when the phone runs low on space.
export function requestPersistence() {
  return navigator.storage?.persist?.().catch(() => false);
}
