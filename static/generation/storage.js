// IndexedDB preserves uploaded reference audio as well as candidate metadata.
const record = (() => {
  let database;
  function open() {
    if (database) return database;
    database = new Promise((resolve, reject) => {
      const request = indexedDB.open("simple-tts-workspace", 1);
      let failed = false;
      const timeout = setTimeout(() => fail(new Error("本地存储打开超时")), 8000);
      function fail(error) {
        failed = true;
        clearTimeout(timeout);
        reject(error);
      }
      request.onupgradeneeded = () => request.result.createObjectStore("workspace");
      request.onsuccess = () => {
        clearTimeout(timeout);
        const db = request.result;
        if (failed) return db.close();
        db.onversionchange = db.onclose = () => {
          database = null;
          db.close();
        };
        resolve(db);
      };
      request.onerror = () => fail(request.error);
      request.onblocked = () => fail(new Error("本地存储被其他页面占用"));
    }).catch(error => {
      database = null;
      throw error;
    });
    return database;
  }
  async function access(key, mode, value) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction("workspace", mode);
      const store = transaction.objectStore("workspace");
      const request = mode === "readonly" ? store.get(key) : store.put(value, key);
      const timer = mode === "readonly" ? setTimeout(() => {
        reject(new Error("读取本地工作区超时"));
      }, 10000) : undefined;
      transaction.oncomplete = () => {
        clearTimeout(timer);
        resolve(request.result);
      };
      transaction.onerror = transaction.onabort = () => {
        clearTimeout(timer);
        reject(transaction.error || new Error("本地读写已中断"));
      };
    });
  }
  return key => ({ load: () => access(key, "readonly"), save: value => access(key, "readwrite", value) });
})();

export const resultStorage = record("results");
export const agentStorage = record("agent-results");
export const roleStorage = record("role-profiles");


export function snapshotResults({ resultGroups, lastGenerationData }) {
  return {
    version: 1,
    groups: structuredClone(resultGroups),
    generationEntries: lastGenerationData ? Array.from(lastGenerationData.entries()) : null,
  };
}

export async function restoreSnapshot(snapshot) {
  if (snapshot?.version !== 1 || !snapshot.groups?.length || !snapshot.generationEntries) return null;
  const data = new FormData();
  for (const [key, value] of snapshot.generationEntries) data.append(key, value);
  const resultGroups = snapshot.groups;
  const versions = resultGroups.flatMap(group => group.versions);
  if (new Set(versions.map(version => version.outputDir)).size > 1) {
    try {
      const original = versions.reduce((earliest, version) =>
        version.outputDir < earliest.outputDir ? version : earliest);
      if (!data.has("batch_candidate") && original.item.candidate_id) {
        data.set("batch_candidate", original.item.candidate_id);
      }
      const url = original.item.url.replace(/[^/]+$/, "metadata.json");
      const metadata = await (await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(5000) })).json();
      for (const version of versions) {
        const moved = metadata.items.find(item => item.previous_url === version.item.url);
        if (moved) {
          version.item = { ...version.item, ...moved };
          version.outputDir = original.outputDir;
        }
      }
    } catch { /* Existing links are available offline. */ }
  }
  const firstId = resultGroups[0]?.versions[0]?.item?.candidate_id;
  if (!data.has("batch_candidate") && firstId) data.set("batch_candidate", firstId);
  return { resultGroups, lastGenerationData: data };
}
