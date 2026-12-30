/* global gsap */
(function () {
  "use strict";

  const root = document.getElementById("root");
  const stage = document.getElementById("scene-stage");
  const progressFill = document.getElementById("progress-fill");
  const chapterBadge = document.getElementById("chapter-badge");
  const theoryBadge = document.getElementById("theory-badge");
  const stampBar = document.getElementById("stamp-bar");
  const captionBox = document.getElementById("caption-box");
  const flashOverlay = document.getElementById("flash-overlay");

  function clipSrc(path) {
    // Timeline clip paths are relative to project root (assets/clips/foo.mp4)
    if (!path) return "";
    if (path.startsWith("http") || path.startsWith("/") || path.startsWith(".")) return path;
    return "../../" + path;
  }

  function makeVideo(src, className) {
    const v = document.createElement("video");
    v.src = clipSrc(src);
    v.muted = true;
    v.playsInline = true;
    v.loop = true;
    v.preload = "auto";
    if (className) v.className = className;
    return v;
  }

  function buildSceneElement(sc) {
    const wrap = document.createElement("div");
    wrap.className = "scene-layer";
    wrap.id = "scene-" + sc.id;
    wrap.dataset.start = String(sc.start);
    wrap.dataset.duration = String(sc.duration);

    const clips = sc.clip_paths || [];

    if (sc.layout === "rapid_montage") {
      const m = document.createElement("div");
      m.className = "montage-wrap";
      clips.slice(0, 3).forEach((cp, idx) => {
        const slot = document.createElement("div");
        slot.className = "montage-slot";
        slot.dataset.idx = String(idx);
        slot.style.opacity = idx === 0 ? "1" : "0";
        slot.appendChild(makeVideo(cp));
        m.appendChild(slot);
      });
      wrap.appendChild(m);
    } else if (sc.layout === "split_stack") {
      const top = document.createElement("div");
      top.className = "split-panel top";
      if (clips[0]) top.appendChild(makeVideo(clips[0]));
      if (sc.top_label) {
        const tl = document.createElement("div");
        tl.className = "panel-label";
        tl.textContent = sc.top_label;
        top.appendChild(tl);
      }

      const divider = document.createElement("div");
      divider.className = "split-divider";

      const bot = document.createElement("div");
      bot.className = "split-panel bottom";
      if (clips[1] || clips[0]) bot.appendChild(makeVideo(clips[1] || clips[0]));
      if (sc.bottom_label) {
        const bl = document.createElement("div");
        bl.className = "panel-label";
        bl.textContent = sc.bottom_label;
        bot.appendChild(bl);
      }

      wrap.appendChild(top);
      wrap.appendChild(bot);
      wrap.appendChild(divider);
    } else if (sc.layout === "interview_frame" || sc.layout === "interview_quote") {
      const frame = document.createElement("div");
      frame.className = "single-frame interview";
      if (clips[0]) frame.appendChild(makeVideo(clips[0]));
      wrap.appendChild(frame);

      if (sc.layout === "interview_quote") {
        const q = document.createElement("div");
        q.className = "quote-card";
        q.textContent = "“" + sc.text + "”";
        wrap.appendChild(q);
      }
    } else if (sc.layout === "universe_map_svg" || sc.layout === "universe_map_close") {
      const board = document.createElement("div");
      board.className = "map-board";
      board.innerHTML =
        '<div class="universe-box real">' +
        '  <h2>UNIVERSE A: REALER-THAN-REAL</h2>' +
        '  <p>Reservoir Dogs • Pulp Fiction • True Romance<br/>Inglourious Basterds • Django • Hateful Eight • OUATIH</p>' +
        '</div>' +
        '<svg class="map-string-svg" viewBox="0 0 960 110" aria-hidden="true">' +
        '  <path class="red-string" d="M 160 0 C 320 110, 640 0, 800 110" fill="none" stroke="#d91e18" stroke-width="10" stroke-linecap="round" stroke-dasharray="1000" stroke-dashoffset="1000" />' +
        '  <circle cx="160" cy="4" r="14" fill="#d91e18" stroke="#0d0c0b" stroke-width="5" />' +
        '  <circle cx="800" cy="106" r="14" fill="#d91e18" stroke="#0d0c0b" stroke-width="5" />' +
        '</svg>' +
        '<div class="universe-box movie">' +
        '  <h2>UNIVERSE B: MOVIE-MOVIE</h2>' +
        '  <p>Kill Bill Vol. 1 &amp; 2 • From Dusk Till Dawn<br/>Grindhouse: Death Proof / Planet Terror</p>' +
        '</div>';
      wrap.appendChild(board);
    } else {
      const frame = document.createElement("div");
      frame.className = "single-frame";
      if (clips[0]) frame.appendChild(makeVideo(clips[0]));
      wrap.appendChild(frame);
    }

    return wrap;
  }

  function renderCaptionAt(groups, t) {
    let activeGroup = null;
    for (let i = 0; i < groups.length; i++) {
      if (t >= groups[i].start - 0.04 && t <= groups[i].end + 0.14) {
        activeGroup = groups[i];
        break;
      }
    }
    if (!activeGroup) {
      captionBox.style.visibility = "hidden";
      return;
    }
    captionBox.style.visibility = "visible";
    captionBox.innerHTML = "";
    (activeGroup.words || []).forEach((w) => {
      const span = document.createElement("span");
      span.className = "cap-word" + (t >= w.start && t <= w.end + 0.06 ? " active" : "");
      span.textContent = w.word;
      captionBox.appendChild(span);
    });
  }

  function buildMasterTimeline(data) {
    const total = Math.max(1, Number(data.total_duration || 120));
    root.dataset.duration = String(total);

    const sceneEls = (data.scenes || []).map((sc) => {
      const el = buildSceneElement(sc);
      stage.appendChild(el);
      return { sc, el };
    });

    const groups = data.caption_groups || [];
    const tl = gsap.timeline({ paused: true });

    // Top progress bar
    tl.to(progressFill, { width: "100%", duration: total, ease: "none" }, 0);

    sceneEls.forEach(({ sc, el }, idx) => {
      const t0 = sc.start;
      const dur = sc.duration;

      tl.set(el, { opacity: 1 }, t0);
      tl.set(el, { opacity: 0 }, t0 + dur);

      // Quick film-burn flash between scenes
      if (idx > 0) {
        tl.fromTo(
          flashOverlay,
          { opacity: 0.45 },
          { opacity: 0, duration: 0.18, ease: "power2.out" },
          t0
        );
      }

      // Dynamic motion per layout
      const vids = el.querySelectorAll("video");
      if (sc.layout === "rapid_montage") {
        const slots = el.querySelectorAll(".montage-slot");
        const step = dur / Math.max(1, slots.length);
        slots.forEach((slot, sIdx) => {
          tl.set(slot, { opacity: 1 }, t0 + sIdx * step);
          if (sIdx < slots.length - 1) {
            tl.set(slot, { opacity: 0 }, t0 + (sIdx + 1) * step);
          }
          const v = slot.querySelector("video");
          if (v) {
            tl.fromTo(v, { scale: 1.0 }, { scale: 1.1, duration: step, ease: "none" }, t0 + sIdx * step);
          }
        });
      } else if (sc.layout === "split_stack") {
        const top = el.querySelector(".split-panel.top");
        const bot = el.querySelector(".split-panel.bottom");
        const div = el.querySelector(".split-divider");
        if (top) tl.fromTo(top, { x: -140 }, { x: 0, duration: 0.35, ease: "power4.out" }, t0);
        if (bot) tl.fromTo(bot, { x: 140 }, { x: 0, duration: 0.35, ease: "power4.out" }, t0 + 0.05);
        if (div) tl.fromTo(div, { scaleX: 0 }, { scaleX: 1, duration: 0.28, ease: "power3.out" }, t0 + 0.08);
        vids.forEach((v) => {
          tl.fromTo(v, { scale: 1.0 }, { scale: 1.06, duration: dur, ease: "none" }, t0);
        });
      } else if (sc.layout === "universe_map_svg" || sc.layout === "universe_map_close") {
        const path = el.querySelector(".red-string");
        if (path) {
          tl.to(path, { strokeDashoffset: 0, duration: Math.min(1.4, dur * 0.45), ease: "power2.inOut" }, t0 + 0.3);
        }
      } else {
        vids.forEach((v) => {
          tl.fromTo(v, { scale: 1.02 }, { scale: 1.09, duration: dur, ease: "none" }, t0);
        });
      }

      // Sync badges, stamp, and captions deterministically via onUpdate
      tl.call(
        () => {
          if (sc.chapter) {
            chapterBadge.textContent = sc.chapter;
            chapterBadge.classList.remove("hidden");
          } else {
            chapterBadge.classList.add("hidden");
          }
          if (sc.theory_tag) {
            theoryBadge.classList.remove("hidden");
          } else {
            theoryBadge.classList.add("hidden");
          }
          if (sc.stamp) {
            stampBar.textContent = sc.stamp;
            stampBar.className = "stamp " + (sc.stamp_color || "yellow");
          } else {
            stampBar.className = "stamp hidden";
          }
        },
        null,
        t0
      );
    });

    // Expose frame-seek helper for HyperFrames / headless Chrome
    window.__HF_TIMELINE__ = tl;
    window.__HF_SEEK__ = function (sec) {
      const clamped = Math.max(0, Math.min(total, sec));
      tl.seek(clamped, false);
      renderCaptionAt(groups, clamped);
      // Sync HTML5 video elements to current scene offset
      sceneEls.forEach(({ sc, el }) => {
        if (clamped >= sc.start && clamped <= sc.end) {
          const local = clamped - sc.start;
          el.querySelectorAll("video").forEach((v) => {
            if (v.readyState >= 1 && isFinite(v.duration) && v.duration > 0) {
              v.currentTime = local % v.duration;
            }
          });
        }
      });
    };

    // Subtle film-grain jitter synced to timeline ticks
    tl.eventCallback("onUpdate", () => {
      renderCaptionAt(groups, tl.time());
    });

    window.__HF_SEEK__(0);
  }

  fetch("./timeline.json")
    .then((res) => res.json())
    .then((data) => buildMasterTimeline(data))
    .catch((err) => {
      console.error("Failed to load timeline.json:", err);
      captionBox.innerHTML = '<span class="cap-word active">TIMELINE MISSING</span>';
    });
})();
