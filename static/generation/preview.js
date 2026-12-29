// Each player owns its audition. Only explicit adoption changes the saved selection.
export function createPreview(select) {
  const playing = new WeakMap();
  function index(group) {
    const preview = playing.get(group);
    if (preview) {
      const i = group.versions.indexOf(preview);
      if (i >= 0 && i !== group.selected) return i;
      playing.delete(group);
    }
    return group.selected;
  }
  function locked(group) {
    return group.manualSelection && index(group) === group.selected;
  }
  return {
    index,
    listen(group, i) {
      if (i === group.selected) playing.delete(group);
      else if (group.versions[i]) playing.set(group, group.versions[i]);
    },
    label(group) {
      const i = index(group);
      if (locked(group)) return "解除锁定";
      return i === group.selected ? "锁定当前版本" : "采用版本 " + group.versions[i].number + " 并锁定";
    },
    apply(group) {
      select(group, index(group), !locked(group));
    },
  };
}
