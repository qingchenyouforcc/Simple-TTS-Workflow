export function createResults({ select, regenerateOne, regenerate, clear, retain, showToast }) {
  const resultsCount = document.querySelector("#results-count");
  const message = document.querySelector("#message");
  const emptyResults = document.querySelector("#empty-results");
  const resultList = document.querySelector("#result-list");
  const resultStatus = document.querySelector("#result-status");
  const clearResults = document.querySelector("#clear-results");
  const regenerateButton = document.querySelector("#regenerate-button");
  const regenerateLabel = regenerateButton.querySelector(".regenerate-label");
  const retainCandidates = document.querySelector("#retain-candidates");
  const candidateHelp = document.querySelector("#candidate-help");
  function renderResultGroups(resultGroups, changedGroup) {
    clearResults.hidden = regenerateButton.hidden = !resultGroups.length;
    emptyResults.hidden = !!resultGroups.length;
    if (changedGroup) {
      const card = resultList.children[resultGroups.indexOf(changedGroup)];
      card.querySelector("audio")?.pause();
      card.replaceWith(renderGroup(changedGroup));
    } else {
      for (const audio of resultList.querySelectorAll("audio")) audio.pause();
      resultList.replaceChildren(...resultGroups.map(renderGroup));
    }
    updateResultsCount(resultGroups.length);
    candidateHelp.hidden = retainCandidates.hidden = !resultGroups.some(group => group.versions.length > 1);
    if (resultGroups.length) renderCandidateSummary(resultGroups);
    else {
      message.className = "message";
      message.textContent = "完成设置并开始生成，你的音频会出现在这里。";
    }
  }

  function renderGroup(group) {
    const version = group.versions[group.selected];
    const card = renderResult({ ...version.item, index: group.index }, version.analysis);
    const controls = document.createElement("div");
    controls.className = "candidate-controls";
    const choices = document.createElement("fieldset");
    choices.className = "candidate-choices";
    const legend = document.createElement("legend");
    legend.textContent = "第 " + group.index + " 条 · 选择保留的版本（切换后试听）";
    choices.append(legend);
    group.versions.forEach((candidate, index) => {
      const label = document.createElement("label");
      label.className = "candidate-choice";
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "candidate-" + group.index;
      radio.value = String(index);
      radio.checked = group.selected === index;
      radio.disabled = generationInProgress;
      radio.addEventListener("change", () => {
        select(group, index);
        resultList.querySelector(`input[name="candidate-${group.index}"]:checked`)?.focus();
      });
      label.append(radio, document.createTextNode("版本 " + candidate.number));
      choices.append(label);
    });
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "secondary-button regenerate-one";
    retry.textContent = "↻ 重新生成 " + regenerationCount + " 次";
    retry.setAttribute("aria-label", "重新生成第 " + group.index + " 条音频");
    retry.disabled = generationInProgress;
    retry.addEventListener("click", () => regenerateOne(group));
    controls.append(choices, retry);
    card.append(controls);
    return card;
  }

  function renderCandidateSummary(resultGroups) {
    const total = resultGroups.reduce((count, group) => count + group.versions.length, 0);
    message.className = "message";
    message.textContent = resultGroups.length + " 条音频 · " + total + " 个候选版本 · 每条保留一个选中版本";
    const directories = [...new Set(resultGroups.map((group) => group.versions[group.selected].outputDir))];
    for (const directory of directories) {
      const row = document.createElement("div");
      row.className = "candidate-directory";
      const path = document.createElement("span");
      path.textContent = directory;
      const copy = document.createElement("button");
      copy.type = "button";
      copy.className = "inline-copy";
      copy.textContent = "复制目录";
      copy.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(directory); showToast("输出目录已复制"); }
        catch { showToast("无法访问剪贴板，请手动复制目录"); }
      });
      row.append(path, copy);
      message.append(row);
    }
  }

  function renderResult(item, emotionAnalysis) {
    const wrapper = document.createElement("article");
    wrapper.className = "result-item";

    const details = document.createElement("div");
    details.className = "result-details";
    const index = document.createElement("span");
    index.className = "result-index";
    index.textContent = String(item.index).padStart(2, "0");

    const copy = document.createElement("div");
    copy.className = "result-copy";
    const title = document.createElement("strong");
    title.textContent = item.downloadName || item.filename || "音频 " + item.index;
    const text = document.createElement("p");
    text.textContent = item.text;
    copy.append(title, text);
    if (emotionAnalysis) {
      if (emotionAnalysis.description || (emotionAnalysis.keywords || []).length > 0) {
        const guidance = document.createElement("p");
        guidance.className = "result-emotion result-guidance";
        const guidanceLabel = document.createElement("strong");
        guidanceLabel.textContent = "辅助提示";
        const guidanceText = document.createElement("span");
        const guidanceParts = [];
        if (emotionAnalysis.description) {
          guidanceParts.push(emotionAnalysis.description);
        }
        if ((emotionAnalysis.keywords || []).length > 0) {
          guidanceParts.push("关键词：" + emotionAnalysis.keywords.join("、"));
        }
        guidanceText.textContent = guidanceParts.join(" · ");
        guidance.append(guidanceLabel, guidanceText);
        copy.append(guidance);
      }
      const emotion = document.createElement("p");
      emotion.className = "result-emotion";
      const label = document.createElement("strong");
      label.textContent = emotionAnalysis.description ? "生成指令" : "情绪分析";
      const instruction = document.createElement("span");
      instruction.textContent = emotionAnalysis.instruction;
      emotion.append(label, instruction);
      copy.append(emotion);
    }
    details.append(index, copy);

    const player = document.createElement("div");
    player.className = "result-player";
    const audio = document.createElement("audio");
    audio.controls = true;
    audio.preload = "none";
    audio.src = item.url;
    audio.setAttribute("aria-label", "试听 " + title.textContent);

    const download = document.createElement("a");
    download.className = "download-link";
    download.href = item.url;
    download.download = item.downloadName || item.filename || "";
    download.title = "下载 " + title.textContent;
    download.setAttribute("aria-label", download.title);
    download.textContent = "↓";
    player.append(audio, download);

    wrapper.append(details, player);
    return wrapper;
  }

  function setLoading(isLoading) {

    generationInProgress = isLoading;
    clearResults.disabled = isLoading;
    retainCandidates.disabled = isLoading;
    for (const control of resultList.querySelectorAll("button, input")) control.disabled = isLoading;
    regenerateButton.disabled = isLoading;
    regenerateButton.setAttribute("aria-busy", String(isLoading));
    regenerateLabel.textContent = isLoading ? "正在生成…" : "重新生成";
  }

  function setResultState(state, label, detail) {
    if (detail) {
      message.className = state === "error" ? "message is-error" : "message";
      message.textContent = detail;
      if (state === "loading") emptyResults.hidden = true;
      else emptyResults.hidden = !resultList.childElementCount;
    }
    resultStatus.className = "result-status is-" + state;
    resultStatus.replaceChildren(document.createElement("i"), label);
  }

  function updateResultsCount(count) {
    resultsCount.textContent = String(count);
    resultsCount.hidden = count === 0;
  }

  let regenerationCount = 3;
  let generationInProgress = false;
  regenerateButton.onclick = regenerate;
  clearResults.onclick = clear;
  retainCandidates.onclick = () => {
    if (confirm("将从磁盘删除所有未选中的版本，此操作无法撤销。确定继续吗？")) retain();
  };
  return {
    render: renderResultGroups, busy: setLoading, status: setResultState,
    setCount(count) {
      regenerationCount = count;
      for (const button of resultList.querySelectorAll(".regenerate-one")) {
        button.textContent = "↻ 重新生成 " + count + " 次";
      }
    },
  };
}
