// IndexedDB preserves uploaded reference audio as well as candidate metadata.
export const resultStorage = (() => {
  let database;
  function open() {
    if (!database) database = new Promise((resolve, reject) => {
      const request = indexedDB.open("simple-tts-workspace", 1);
      request.onupgradeneeded = () => request.result.createObjectStore("workspace");
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error("本地存储被其他页面占用"));
    });
    return database;
  }
  async function access(mode, value) {
    const db = await open();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction("workspace", mode);
      const store = transaction.objectStore("workspace");
      const request = mode === "readonly" ? store.get("results") : store.put(value, "results");
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = () => reject(transaction.error);
      transaction.onabort = () => reject(transaction.error || new Error("本地保存已中断"));
    });
  }
  return { load: () => access("readonly"), save: (value) => access("readwrite", value) };
})();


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
      const metadata = await (await fetch(url, { cache: "no-store" })).json();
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
