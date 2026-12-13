"use strict";

// Everything stays in this page. No analytics, uploads, or third-party requests.
const copyStatus = document.getElementById("copy-status");

function fallbackCopy(text) {
  const buffer = document.createElement("textarea");
  buffer.value = text;
  buffer.className = "clipboard-buffer";
  buffer.setAttribute("readonly", "");
  buffer.setAttribute("aria-hidden", "true");
  document.body.append(buffer);
  buffer.select();
  buffer.setSelectionRange(0, text.length);
  let copied = false;
  try {
    copied = document.execCommand("copy");
  } finally {
    buffer.remove();
  }
  return copied;
}

for (const button of document.querySelectorAll("[data-copy]")) {
  const originalLabel = button.textContent;
  let resetTimer;
  button.addEventListener("click", async () => {
    const code = document.getElementById(button.dataset.copy);
    if (!code) return;
    const text = code.textContent.trim();
    window.clearTimeout(resetTimer);
    button.disabled = true;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        try {
          await navigator.clipboard.writeText(text);
          copied = true;
        } catch {
          copied = fallbackCopy(text);
        }
      } else {
        copied = fallbackCopy(text);
      }
    } catch {
      copied = false;
    } finally {
      button.disabled = false;
      button.focus({ preventScroll: true });
    }
    copyStatus.textContent = "";
    if (copied) {
      button.textContent = "복사했어요 ✓";
      button.classList.add("copied");
      copyStatus.textContent =
        "설치 명령을 복사했습니다. 터미널에 붙여 넣기 전에 내용을 확인하세요.";
      resetTimer = window.setTimeout(() => {
        button.textContent = originalLabel;
        button.classList.remove("copied");
      }, 2200);
    } else {
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(code);
      selection.removeAllRanges();
      selection.addRange(range);
      copyStatus.textContent =
        "자동 복사를 사용할 수 없습니다. 선택된 명령을 Ctrl+C 또는 Command+C로 복사하세요.";
    }
  });
}

// A real, locally supplied screenshot replaces the useful text fallback when available.
const editorImage = document.getElementById("editor-image");
if (editorImage && editorImage.dataset.src) {
  editorImage.addEventListener("load", () => {
    if (editorImage.naturalWidth === 0) return;
    editorImage.hidden = false;
    const fallback = document.getElementById("editor-fallback");
    if (fallback) fallback.hidden = true;
  });
  editorImage.addEventListener("error", () => {
    editorImage.hidden = true;
  });
  editorImage.src = editorImage.dataset.src;
}

// No source is attached until motion is allowed. Reduced motion means no video request.
const heroVideo = document.getElementById("hero-video");
const motionToggle = document.getElementById("hero-motion-toggle");
if (heroVideo && motionToggle && window.matchMedia) {
  const motionPreference = window.matchMedia(
    "(prefers-reduced-motion: reduce)",
  );
  let userPaused = false;
  let generation = 0;
  let failed = false;

  function showState(playing, label) {
    motionToggle.textContent =
      label || (playing ? "배경 영상 일시정지" : "배경 영상 재생");
    motionToggle.setAttribute("aria-pressed", String(playing));
  }

  async function reconcileMotion() {
    const current = ++generation;
    motionToggle.hidden = false;
    if (motionPreference.matches) {
      heroVideo.pause();
      heroVideo.hidden = true;
      if (heroVideo.hasAttribute("src")) {
        heroVideo.removeAttribute("src");
        heroVideo.load();
      }
      motionToggle.disabled = true;
      showState(false, "동작 줄이기 · 정지 이미지");
      return;
    }
    motionToggle.disabled = failed;
    if (failed || userPaused || document.hidden) {
      heroVideo.pause();
      showState(false, failed ? "정지 이미지 표시 중" : undefined);
      return;
    }
    if (!heroVideo.hasAttribute("src")) heroVideo.src = heroVideo.dataset.src;
    heroVideo.muted = true;
    try {
      await heroVideo.play();
      if (current !== generation) return;
      heroVideo.hidden = false;
      showState(true);
    } catch {
      if (current !== generation) return;
      heroVideo.hidden = true;
      showState(false);
    }
  }

  motionToggle.addEventListener("click", () => {
    if (motionPreference.matches || failed) return;
    userPaused = !heroVideo.paused;
    reconcileMotion();
  });
  heroVideo.addEventListener("error", () => {
    // Removing a source for reduced motion must not mark the poster fallback as failed.
    if (!heroVideo.hasAttribute("src")) return;
    failed = true;
    heroVideo.hidden = true;
    reconcileMotion();
  });
  motionPreference.addEventListener("change", reconcileMotion);
  document.addEventListener("visibilitychange", reconcileMotion);
  reconcileMotion();
}
