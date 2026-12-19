export const sameName = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();

// Old drafts have no profileId. Offer a link on explicit save/apply only.
export function linkedDraft(roles, profile) {
  if (!profile) return null;
  return (profile.id && roles.find(role => role.profileId === profile.id)) ||
    roles.find(role => !role.profileId && sameName(role.name, profile.name)) || null;
}

export function roleRows(profiles, roles, legacy) {
  const rows = profiles.map(stored => ({stored, draft: linkedDraft(roles, stored), entry: stored}));
  for (const draft of roles) {
    if (!rows.some(row => row.draft === draft)) rows.push({entry: draft, draft});
  }
  for (const entry of legacy) {
    if (!profiles.some(item => sameName(item.name, entry.name))) rows.push({entry, legacy: true});
  }
  return rows;
}

export function syncProfile(draft, values, profileId) {
  // Keep identity for the generation WeakMap, including all selected takes.
  Object.assign(draft, values, {profileId});
}
