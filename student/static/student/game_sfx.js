/* PandaSpeak shared game sound effects.
 *
 * One small WebAudio module for every student game page, following the
 * Treasure Hunt pattern: all effects are synthesized tones — no audio
 * files, nothing to license. The mute preference is shared by every
 * game that uses this module and persisted in localStorage under
 * "pandaspeak_sfx_muted" (Treasure Hunt keeps its own in-page toggle).
 *
 * Usage: include this script, then call PandaSfx.play('correct') etc.
 * Any element with [data-ps-sfx-toggle] becomes the mute toggle; its
 * label is kept in sync by the module. Audio is initialized lazily on
 * the first user interaction, per browser autoplay rules, and playing
 * a sound never blocks or delays gameplay — every call is fire and
 * forget inside a try/catch.
 */
(function () {
  "use strict";
  var STORAGE_KEY = "pandaspeak_sfx_muted";
  var AC = null;

  function muted() {
    try { return localStorage.getItem(STORAGE_KEY) === "1"; } catch (e) { return false; }
  }
  function setMuted(on) {
    try { localStorage.setItem(STORAGE_KEY, on ? "1" : "0"); } catch (e) {}
    syncToggles();
  }
  function audioCtx() {
    if (!AC) {
      try { AC = new (window.AudioContext || window.webkitAudioContext)(); }
      catch (e) { return null; }
    }
    if (AC && AC.state === "suspended") { AC.resume(); }
    return AC;
  }
  document.addEventListener("pointerdown", function () { audioCtx(); }, { once: true });

  function tone(freq, delay, dur, type, vol, slideTo) {
    var ctx = audioCtx(); if (!ctx) return;
    var t = ctx.currentTime + (delay || 0);
    var osc = ctx.createOscillator(), gain = ctx.createGain();
    osc.type = type || "sine";
    osc.frequency.setValueAtTime(freq, t);
    if (slideTo) { osc.frequency.exponentialRampToValueAtTime(slideTo, t + dur); }
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(vol || 0.08, t + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    osc.connect(gain); gain.connect(ctx.destination);
    osc.start(t); osc.stop(t + dur + 0.05);
  }

  var EFFECTS = {
    /* Button / tap feedback. */
    click: function () { tone(660, 0, 0.08, "triangle", 0.06); },
    /* A word/card is placed or a tile is picked up. */
    place: function () { tone(620, 0, 0.09, "sine", 0.1); tone(880, 0.05, 0.09, "sine", 0.08); },
    /* The panda makes its move (Word Chain). */
    panda: function () { tone(392, 0, 0.12, "triangle", 0.08); tone(523.25, 0.11, 0.16, "triangle", 0.08); },
    /* Correct answer — same rising chime as Treasure Hunt. */
    correct: function () {
      [523.25, 659.25, 783.99, 1046.5].forEach(function (f, i) { tone(f, i * 0.07, 0.18, "triangle", 0.07); });
    },
    /* Wrong answer — same low buzz as Treasure Hunt, kept quiet. */
    wrong: function () { tone(196, 0, 0.16, "sawtooth", 0.035); tone(147, 0.14, 0.22, "sawtooth", 0.035); },
    /* A quiz/panel is revealed. */
    reveal: function () { tone(1318.5, 0, 0.12, "sine", 0.05); tone(1568, 0.07, 0.14, "sine", 0.05); },
    /* Win / round complete — Treasure Hunt chest fanfare. */
    win: function () {
      [523.25, 659.25, 783.99, 1046.5, 783.99, 1046.5, 1318.5].forEach(function (f, i) { tone(f, i * 0.1, 0.3, "triangle", 0.08); });
      tone(261.6, 0.6, 0.5, "sine", 0.05); tone(392, 0.6, 0.5, "sine", 0.05); tone(523.25, 0.6, 0.5, "sine", 0.05);
    },
    /* Game over — a short descending sting. */
    over: function () { tone(392, 0, 0.16, "triangle", 0.07); tone(329.63, 0.14, 0.16, "triangle", 0.07); tone(261.63, 0.28, 0.3, "triangle", 0.07); }
  };

  function play(name) {
    if (muted()) return;
    try { if (EFFECTS[name]) EFFECTS[name](); } catch (e) {}
  }

  function syncToggles() {
    var off = muted();
    document.querySelectorAll("[data-ps-sfx-toggle]").forEach(function (btn) {
      btn.textContent = off ? "🔇 Sound Off" : "🔊 Sound On";
      btn.setAttribute("aria-pressed", off ? "true" : "false");
    });
  }
  function bindToggles() {
    document.querySelectorAll("[data-ps-sfx-toggle]").forEach(function (btn) {
      if (btn.getAttribute("data-ps-sfx-bound")) return;
      btn.setAttribute("data-ps-sfx-bound", "1");
      btn.addEventListener("click", function () {
        setMuted(!muted());
        if (!muted()) play("click");
      });
    });
    syncToggles();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindToggles);
  } else { bindToggles(); }

  window.PandaSfx = { play: play, muted: muted, setMuted: setMuted, syncToggles: syncToggles };
})();
