/* disney_choreography.js — Disney's 12 Principles of Animation + MotionMaxxing
 * Pure seek-safe helper layer loaded after gsap.min.js and motion.js.
 * Exposes window.Disney (all animations are pure functions of timeline frame/time).
 *
 * Principles encoded:
 *   1. Squash & Stretch   -> D.squashLand, D.squashPress
 *   2. Anticipation       -> D.anticipateLaunch, D.arcCursor (pause before press)
 *   3. Staging            -> D.oversizeArrival, focal scale & depth
 *   4. Pose-to-Pose       -> explicit M.kf frame keys everywhere
 *   5. Follow-Through     -> D.overlapGroup (staggered secondary lag)
 *   6. Slow-In / Slow-Out -> Motion.ease measured curves (no flat linear entries)
 *   7. Arcs               -> D.arcCursor (quadratic Bezier arc path)
 *   8. Secondary Action   -> D.rippleBurst, floating companion pills/shadows
 *   9. Timing             -> frame-exact beats synchronized to speech word_timings
 *  10. Exaggeration       -> D.oversizeArrival (1.55x-1.85x crash-in, never 0->1 fade)
 *  11. Solid Drawing      -> 3D bevel/perspective handled in CSS + crisp SVG geometry
 *  12. Appeal             -> D.livingDrift (subtle continuous motion; zero dead frames)
 */
(function (root) {
  'use strict';

  function asList(el) {
    if (!el) return [];
    if (typeof el === 'string') return Array.prototype.slice.call(document.querySelectorAll(el));
    if (Array.isArray(el)) return el.filter(Boolean);
    if (typeof el.length === 'number' && !el.tagName) return Array.prototype.slice.call(el);
    return [el];
  }

  function quadBezier(p0, p1, p2, u) {
    var inv = 1 - u;
    return inv * inv * p0 + 2 * inv * u * p1 + u * u * p2;
  }

  /**
   * 1. Squash & Stretch landing — element drops/arrives, squashes on impact, settles cleanly.
   */
  function squashLand(M, el, frame, opts) {
    opts = opts || {};
    var items = asList(el);
    if (!items.length) return;
    var dropY = opts.dropY != null ? opts.dropY : -68;
    var enterF = opts.enterFrames != null ? opts.enterFrames : 7;
    var sqX = opts.squashX != null ? opts.squashX : 1.15;
    var sqY = opts.squashY != null ? opts.squashY : 0.85;
    var rebX = opts.reboundX != null ? opts.reboundX : 0.95;
    var rebY = opts.reboundY != null ? opts.reboundY : 1.05;

    M.show(items, frame, opts.hideAt);
    M.kf(items, 'y', [
      [frame, dropY, 'cruise'],
      [frame + enterF, 0, 'whip'],
      [frame + enterF + 4, -6, 'softLand'],
      [frame + enterF + 9, 0, 'softInOut'],
    ]);
    M.kf(items, 'scaleX', [
      [frame, 0.92, 'cruise'],
      [frame + enterF, sqX, 'softInOut'],
      [frame + enterF + 4, rebX, 'softLand'],
      [frame + enterF + 9, 1.0, 'softInOut'],
    ]);
    M.kf(items, 'scaleY', [
      [frame, 1.09, 'cruise'],
      [frame + enterF, sqY, 'softInOut'],
      [frame + enterF + 4, rebY, 'softLand'],
      [frame + enterF + 9, 1.0, 'softInOut'],
    ]);
    M.mark(frame + enterF, 'impact', opts.label || 'squash_land');
  }

  /**
   * 1b. Tactile physical button/card press (2-3 frames squash + snappy recovery).
   */
  function squashPress(M, el, frame, opts) {
    opts = opts || {};
    var items = asList(el);
    if (!items.length) return;
    var downF = opts.downFrames != null ? opts.downFrames : 3;
    var upF = opts.upFrames != null ? opts.upFrames : 6;
    var sx = opts.scaleX != null ? opts.scaleX : 1.06;
    var sy = opts.scaleY != null ? opts.scaleY : 0.89;
    var yDip = opts.yDip != null ? opts.yDip : 6;

    M.kf(items, 'scaleX', [
      [frame, 1.0, 'cruise'],
      [frame + downF, sx, 'softInOut'],
      [frame + downF + Math.ceil(upF * 0.55), 0.985, 'snapSettle'],
      [frame + downF + upF, 1.0, 'softLand'],
    ]);
    M.kf(items, 'scaleY', [
      [frame, 1.0, 'cruise'],
      [frame + downF, sy, 'softInOut'],
      [frame + downF + Math.ceil(upF * 0.55), 1.03, 'snapSettle'],
      [frame + downF + upF, 1.0, 'softLand'],
    ]);
    M.kf(items, 'y', [
      [frame, 0, 'cruise'],
      [frame + downF, yDip, 'softInOut'],
      [frame + downF + upF, 0, 'softLand'],
    ]);
    M.mark(frame, 'press', opts.label || 'squash_press');
  }

  /**
   * 2. Anticipation — brief wind-up opposite to travel direction before launch.
   */
  function anticipateLaunch(M, el, frame, dx, dy, opts) {
    opts = opts || {};
    var items = asList(el);
    if (!items.length) return;
    var windF = opts.windFrames != null ? opts.windFrames : 4;
    var goF = opts.launchFrames != null ? opts.launchFrames : 10;
    var mode = opts.mode || 'enter'; // 'enter' or 'exit'

    if (mode === 'enter') {
      var sx = -(dx || 0) * 0.12;
      var sy = -(dy || 0) * 0.12;
      M.show(items, frame, opts.hideAt);
      M.kf(items, 'x', [
        [frame, dx || 0, 'cruise'],
        [frame + Math.max(2, Math.round(goF * 0.7)), sx, 'whip'],
        [frame + goF, 0, 'softLand'],
      ]);
      M.kf(items, 'y', [
        [frame, dy || 0, 'cruise'],
        [frame + Math.max(2, Math.round(goF * 0.7)), sy, 'whip'],
        [frame + goF, 0, 'softLand'],
      ]);
    } else {
      var ax = -(dx || 0) * 0.08;
      var ay = -(dy || 0) * 0.08;
      M.kf(items, 'x', [
        [frame, 0, 'cruise'],
        [frame + windF, ax, 'softInOut'],
        [frame + windF + goF, dx || 0, 'accelExit'],
      ]);
      M.kf(items, 'y', [
        [frame, 0, 'cruise'],
        [frame + windF, ay, 'softInOut'],
        [frame + windF + goF, dy || 0, 'accelExit'],
      ]);
      if (opts.hideAfter !== false) {
        M.hide(items, frame + windF + goF, opts.label || 'anticipate_exit');
      }
    }
  }

  /**
   * 5. Follow-Through & Overlapping Action — staggered entrances with varied settle tails.
   */
  function overlapGroup(M, items, startFrame, staggerF, opts) {
    opts = opts || {};
    var list = asList(items);
    var gap = staggerF != null ? staggerF : 3;
    var fromY = opts.fromY != null ? opts.fromY : 42;
    var fromX = opts.fromX != null ? opts.fromX : 0;
    var durF = opts.frames != null ? opts.frames : 11;

    list.forEach(function (el, idx) {
      var at = startFrame + idx * gap;
      M.show(el, at, opts.hideAt);
      if (fromX) {
        M.kf(el, 'x', [
          [at, fromX, 'cruise'],
          [at + durF, 0, 'snapSettle'],
        ]);
      }
      if (fromY) {
        M.kf(el, 'y', [
          [at, fromY, 'cruise'],
          [at + durF, 0, 'snapSettle'],
        ]);
      }
      M.kf(el, 'scale', [
        [at, opts.fromScale != null ? opts.fromScale : 0.94, 'cruise'],
        [at + durF, 1.0, 'popOver'],
      ]);
      if (opts.tiltDeg) {
        var r0 = (idx % 2 === 0 ? -1 : 1) * opts.tiltDeg;
        M.kf(el, 'rotation', [
          [at, r0, 'cruise'],
          [at + durF + 3, 0, 'softLand'],
        ]);
      }
    });
  }

  /**
   * 7. Arcs + 2. Anticipation + 1. Squash & Stretch — quadratic Bezier cursor with ripple & target click.
   */
  function arcCursor(M, cursorEl, fromPt, toPt, startFrame, durF, clickFrame, opts) {
    opts = opts || {};
    var cur = asList(cursorEl)[0];
    if (!cur) return;
    var endMove = startFrame + durF;
    var ctrlX = opts.ctrlX != null ? opts.ctrlX : (fromPt.x + toPt.x) * 0.5 + (opts.arcOffsetX || -95);
    var ctrlY = opts.ctrlY != null ? opts.ctrlY : Math.min(fromPt.y, toPt.y) - (opts.arcLift || 110);
    var easeFn = M.ease.softLand;

    var xKeys = [];
    var yKeys = [];
    var steps = Math.max(8, Math.min(28, durF));
    for (var i = 0; i <= steps; i++) {
      var u = i / steps;
      var e = easeFn(u);
      var f = Math.round(startFrame + u * durF);
      var px = quadBezier(fromPt.x, ctrlX, toPt.x, e);
      var py = quadBezier(fromPt.y, ctrlY, toPt.y, e);
      if (xKeys.length === 0 || xKeys[xKeys.length - 1][0] !== f) {
        xKeys.push([f, +px.toFixed(1), 'cruise']);
        yKeys.push([f, +py.toFixed(1), 'cruise']);
      }
    }
    if (xKeys[xKeys.length - 1][0] < endMove) {
      xKeys.push([endMove, toPt.x, 'cruise']);
      yKeys.push([endMove, toPt.y, 'cruise']);
    }

    M.show(cur, startFrame, opts.hideAt);
    M.kf(cur, 'x', xKeys);
    M.kf(cur, 'y', yKeys);
    M.kf(cur, 'scale', [
      [startFrame, opts.fromScale != null ? opts.fromScale : 2.1, 'cruise'],
      [endMove, 1.0, 'softLand'],
    ]);

    if (clickFrame != null) {
      // Hold/anticipation right before press, then crisp squash + release
      M.kf(cur, 'scale', [
        [clickFrame - 2, 1.0, 'cruise'],
        [clickFrame, 1.08, 'softInOut'],
        [clickFrame + 3, 0.78, 'softInOut'],
        [clickFrame + 8, 1.0, 'softLand'],
      ]);
      M.mark(clickFrame, 'click', opts.label || 'cursor_click');
      if (opts.targetEl) {
        squashPress(M, opts.targetEl, clickFrame + 1, {
          scaleX: 1.05,
          scaleY: 0.90,
          yDip: 5,
          label: opts.label || 'target_press',
        });
      }
      if (opts.rippleEl) {
        rippleBurst(M, opts.rippleEl, clickFrame + 1, toPt.x, toPt.y, opts.rippleSize || 110);
      }
    }
  }

  /**
   * 8. Secondary Action — expanding bright vector ring ripple on click/impact.
   */
  function rippleBurst(M, rippleEl, frame, cx, cy, maxSize) {
    var r = asList(rippleEl)[0];
    if (!r) return;
    var durF = 20;
    r.style.left = (cx - maxSize / 2) + 'px';
    r.style.top = (cy - maxSize / 2) + 'px';
    r.style.width = maxSize + 'px';
    r.style.height = maxSize + 'px';
    M.show(r, frame, frame + durF + 1);
    M.kf(r, 'scale', [
      [frame, 0.12, 'cruise'],
      [frame + durF, 1.55, 'softLand'],
    ]);
    M.kf(r, 'opacity', [
      [frame, 1.0, 'cruise'],
      [frame + durF, 0.0, 'softLand'],
    ]);
  }

  /**
   * 10. Exaggeration + MotionMaxxing Rule #7 — Arrival decelerates from oversize (never 0->1 fade).
   */
  function oversizeArrival(M, el, frame, fromScale, opts) {
    opts = opts || {};
    var items = asList(el);
    if (!items.length) return;
    var sc0 = fromScale != null ? fromScale : 1.62;
    var durF = opts.frames != null ? opts.frames : 10;
    var rot0 = opts.fromRotation != null ? opts.fromRotation : 0;

    M.show(items, frame, opts.hideAt);
    M.kf(items, 'scale', [
      [frame, sc0, 'cruise'],
      [frame + durF, 1.0, opts.ease || 'crashIn'],
    ]);
    if (rot0) {
      M.kf(items, 'rotation', [
        [frame, rot0, 'cruise'],
        [frame + durF, 0, 'softLand'],
      ]);
    }
    if (opts.fromY) {
      M.kf(items, 'y', [
        [frame, opts.fromY, 'cruise'],
        [frame + durF, 0, 'softLand'],
      ]);
    }
    M.mark(frame, 'oversize', opts.label || 'oversize_arrival');
  }

  /**
   * 12. Appeal / No Dead Frame (Gate G2) — smooth deterministic breathing drift.
   * Always attach to a wrapper element (M.wrap) so transforms never clash with enter/press.
   */
  function livingDrift(M, el, startFrame, endFrame, ampX, ampY, rotDeg, freq) {
    var items = asList(el);
    if (!items.length) return;
    var ax = ampX != null ? ampX : 4;
    var ay = ampY != null ? ampY : 7;
    var rd = rotDeg != null ? rotDeg : 0.6;
    var fq = freq != null ? freq : 0.085;
    var step = 6;
    var xKeys = [];
    var yKeys = [];
    var rKeys = [];
    for (var f = startFrame; f <= endFrame; f += step) {
      var u = (f - startFrame) * fq;
      xKeys.push([f, +(Math.sin(u * 0.7) * ax).toFixed(2), 'softInOut']);
      yKeys.push([f, +(Math.cos(u) * ay).toFixed(2), 'softInOut']);
      rKeys.push([f, +(Math.sin(u * 0.55) * rd).toFixed(2), 'softInOut']);
    }
    if (xKeys[xKeys.length - 1][0] < endFrame) {
      var uf = (endFrame - startFrame) * fq;
      xKeys.push([endFrame, +(Math.sin(uf * 0.7) * ax).toFixed(2), 'softInOut']);
      yKeys.push([endFrame, +(Math.cos(uf) * ay).toFixed(2), 'softInOut']);
      rKeys.push([endFrame, +(Math.sin(uf * 0.55) * rd).toFixed(2), 'softInOut']);
    }
    if (ax) M.kf(items, 'x', xKeys);
    if (ay) M.kf(items, 'y', yKeys);
    if (rd) M.kf(items, 'rotation', rKeys);
  }

  /**
   * Animated SVG stroke draw (pose-to-pose path reveal) for icons, crosses, checkmarks, curves.
   */
  function drawStroke(M, pathEl, frame, durF, opts) {
    opts = opts || {};
    var paths = asList(pathEl);
    paths.forEach(function (p) {
      var len = 0;
      try { len = Math.ceil(p.getTotalLength()); } catch (e) { len = 400; }
      if (!len || !isFinite(len)) len = 400;
      p.style.strokeDasharray = String(len);
      p.style.strokeDashoffset = String(len);
      M.kf(p, 'strokeDashoffset', [
        [frame, len, 'cruise'],
        [frame + durF, 0, opts.ease || 'softLand'],
      ]);
    });
  }

  /**
   * 7b. Exact DOM-measured arc cursor — ALWAYS clicks dead-center on targetEl regardless of layout.
   */
  function arcCursorToEl(M, cursorEl, fromPt, targetEl, startFrame, durF, clickFrame, opts) {
    opts = opts || {};
    var cur = asList(cursorEl)[0];
    var tgt = asList(targetEl)[0];
    if (!cur || !tgt) return;

    var host = cur.offsetParent || cur.parentElement || document.body;
    var hostR = host.getBoundingClientRect();
    var tgtR = tgt.getBoundingClientRect();
    var tipX = opts.tipOffsetX != null ? opts.tipOffsetX : 12;
    var tipY = opts.tipOffsetY != null ? opts.tipOffsetY : 8;
    var toPt = {
      x: Math.round((tgtR.left - hostR.left) + tgtR.width * (opts.anchorX != null ? opts.anchorX : 0.5) - tipX),
      y: Math.round((tgtR.top - hostR.top) + tgtR.height * (opts.anchorY != null ? opts.anchorY : 0.5) - tipY),
    };
    var burstPt = {
      x: Math.round((tgtR.left - hostR.left) + tgtR.width * (opts.anchorX != null ? opts.anchorX : 0.5)),
      y: Math.round((tgtR.top - hostR.top) + tgtR.height * (opts.anchorY != null ? opts.anchorY : 0.5)),
    };

    var endMove = startFrame + durF;
    var ctrlX = (fromPt.x + toPt.x) * 0.5 + (opts.arcOffsetX || -70);
    var ctrlY = Math.min(fromPt.y, toPt.y) - (opts.arcLift || 85);
    var easeFn = M.ease.softLand;

    var xKeys = [];
    var yKeys = [];
    var steps = Math.max(8, Math.min(26, durF));
    for (var i = 0; i <= steps; i++) {
      var u = i / steps;
      var e = easeFn(u);
      var f = Math.round(startFrame + u * durF);
      var px = quadBezier(fromPt.x, ctrlX, toPt.x, e);
      var py = quadBezier(fromPt.y, ctrlY, toPt.y, e);
      if (xKeys.length === 0 || xKeys[xKeys.length - 1][0] !== f) {
        xKeys.push([f, +px.toFixed(1), 'cruise']);
        yKeys.push([f, +py.toFixed(1), 'cruise']);
      }
    }
    if (xKeys[xKeys.length - 1][0] < endMove) {
      xKeys.push([endMove, toPt.x, 'cruise']);
      yKeys.push([endMove, toPt.y, 'cruise']);
    }

    M.show(cur, startFrame, opts.hideAt);
    M.kf(cur, 'x', xKeys);
    M.kf(cur, 'y', yKeys);
    M.kf(cur, 'scale', [
      [startFrame, opts.fromScale != null ? opts.fromScale : 1.75, 'cruise'],
      [endMove, 1.0, 'softLand'],
    ]);

    if (clickFrame != null) {
      M.kf(cur, 'scale', [
        [clickFrame - 2, 1.0, 'cruise'],
        [clickFrame, 1.12, 'softInOut'],
        [clickFrame + 3, 0.72, 'softInOut'],
        [clickFrame + 8, 1.0, 'softLand'],
      ]);
      M.mark(clickFrame, 'click', opts.label || 'cursor_click');
      if (opts.pressTarget !== false) {
        squashPress(M, tgt, clickFrame + 1, {
          scaleX: 1.07,
          scaleY: 0.89,
          yDip: 5,
          label: opts.label || 'target_press',
        });
      }
      if (opts.rippleEl) {
        rippleBurst(M, opts.rippleEl, clickFrame + 1, burstPt.x, burstPt.y, opts.rippleSize || 130);
      }
      if (opts.rippleEl2) {
        rippleBurst(M, opts.rippleEl2, clickFrame + 4, burstPt.x, burstPt.y, (opts.rippleSize || 130) * 1.45);
      }
      if (opts.burstEl) {
        spawnClickBurst(M, opts.burstEl, clickFrame + 1, burstPt.x, burstPt.y);
      }
      if (opts.flashRing) {
        buttonFlash(M, opts.flashRing, clickFrame, opts.flashFill || 'rgba(56,189,248,0.46)', opts.flashGlow || '#38BDF8');
      }
      if (opts.screenFlashEl) {
        screenFlash(M, opts.screenFlashEl, clickFrame, opts.screenFlashPeak != null ? opts.screenFlashPeak : 0.30);
      }
    }
  }

  /**
   * 8b. Large dramatic radial spark burst at exact click/impact coordinates.
   */
  function spawnClickBurst(M, burstEl, frame, cx, cy) {
    var b = asList(burstEl)[0];
    if (!b) return;
    b.style.left = cx + 'px';
    b.style.top = cy + 'px';
    var durF = 20;
    M.show(b, frame, frame + durF + 1);
    M.kf(b, 'scale', [
      [frame, 0.25, 'cruise'],
      [frame + durF, 2.15, 'whip'],
    ]);
    M.kf(b, 'rotation', [
      [frame, 0, 'cruise'],
      [frame + durF, 28, 'softLand'],
    ]);
    M.kf(b, 'opacity', [
      [frame, 1.0, 'cruise'],
      [frame + durF, 0.0, 'softLand'],
    ]);
  }

  /**
   * 8c. Glowing button fill flash on click (lights up real UI focus rings or CTA buttons).
   */
  function buttonFlash(M, ringEl, frame, fillRgba, glowColor) {
    var el = asList(ringEl)[0];
    if (!el) return;
    var fill = fillRgba || 'rgba(56,189,248,0.42)';
    var glow = glowColor || '#38BDF8';
    var cs = window.getComputedStyle(el);
    var origBg = el.style.backgroundColor || cs.backgroundColor || 'rgba(0,0,0,0)';
    var origShadow = el.style.boxShadow || (cs.boxShadow && cs.boxShadow !== 'none' ? cs.boxShadow : '0 0 28px rgba(56,189,248,0.65)');
    M.kf(el, 'backgroundColor', [
      [frame - 1, origBg, 'cruise'],
      [frame + 1, fill, 'cruise'],
      [frame + 12, origBg, 'softLand'],
    ]);
    M.kf(el, 'boxShadow', [
      [frame - 1, origShadow, 'cruise'],
      [frame + 1, '0 0 58px ' + glow + ', inset 0 0 36px ' + glow, 'cruise'],
      [frame + 12, origShadow, 'softLand'],
    ]);
    M.kf(el, 'scale', [
      [frame, 1.0, 'cruise'],
      [frame + 3, 1.16, 'whip'],
      [frame + 12, 1.0, 'softLand'],
    ]);
  }

  /**
   * 8d. Full-screen radial impact flash overlay (8 frames, zero dead energy).
   */
  function screenFlash(M, flashEl, frame, peakOpacity) {
    var el = asList(flashEl)[0];
    if (!el) return;
    var pk = peakOpacity != null ? peakOpacity : 0.32;
    M.show(el, frame, frame + 9);
    M.kf(el, 'opacity', [
      [frame, 0.0, 'cruise'],
      [frame + 1, pk, 'cruise'],
      [frame + 8, 0.0, 'softLand'],
    ]);
  }

  /**
   * 12b. Continuous rhythmic beacon pulse for CTA buttons & live stamps.
   */
  function pulseBeacon(M, el, startFrame, endFrame, periodF, scaleMax) {
    var items = asList(el);
    if (!items.length) return;
    var per = periodF != null ? Math.max(8, periodF) : 22;
    var half = Math.max(4, Math.round(per / 2));
    var sm = scaleMax != null ? scaleMax : 1.06;
    var keys = [];
    var f = startFrame;
    var hi = false;
    while (f <= endFrame) {
      keys.push([f, hi ? sm : 1.0, 'softInOut']);
      hi = !hi;
      f += half;
    }
    if (keys.length < 2) {
      keys.push([endFrame, 1.0, 'softInOut']);
    }
    M.kf(items, 'scale', keys);
  }

  /**
   * 10b. Cinematic micro-punch shake on heavy impacts/stamps/errors.
   */
  function cameraPunch(M, el, frame, strength) {
    var items = asList(el);
    if (!items.length) return;
    var s = strength != null ? strength : 10;
    M.kf(items, 'x', [
      [frame, 0, 'cruise'],
      [frame + 1, -s, 'cruise'],
      [frame + 2, s, 'cruise'],
      [frame + 3, -Math.round(s * 0.5), 'cruise'],
      [frame + 5, 0, 'softLand'],
    ]);
    M.kf(items, 'y', [
      [frame, 0, 'cruise'],
      [frame + 1, Math.round(s * 0.6), 'cruise'],
      [frame + 3, -Math.round(s * 0.3), 'cruise'],
      [frame + 5, 0, 'softLand'],
    ]);
  }

  root.Disney = {
    squashLand: squashLand,
    squashPress: squashPress,
    anticipateLaunch: anticipateLaunch,
    overlapGroup: overlapGroup,
    arcCursor: arcCursor,
    arcCursorToEl: arcCursorToEl,
    rippleBurst: rippleBurst,
    spawnClickBurst: spawnClickBurst,
    buttonFlash: buttonFlash,
    screenFlash: screenFlash,
    pulseBeacon: pulseBeacon,
    oversizeArrival: oversizeArrival,
    livingDrift: livingDrift,
    drawStroke: drawStroke,
    cameraPunch: cameraPunch,
  };
})(typeof window !== 'undefined' ? window : this);
