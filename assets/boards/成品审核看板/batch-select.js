'use strict';
(() => {
  const cardSelector = '.card[data-review-id][data-editable="true"]';
  const controlSelector = 'button:not(.visual), a, input, textarea, select, label, summary, details, [contenteditable="true"]';
  function mount({grid, toolbar, onUpdate = () => {}}) {
    const style = document.createElement('style');
    style.textContent = `
      .kv-select-tools {display:flex;align-items:center;flex-wrap:wrap;gap:8px}
      .kv-select-tools button {padding:5px 11px;border:1px solid var(--line,#ccd3cb);border-radius:7px;background:var(--panel,#fff);color:var(--ink,#223c34);font:inherit;cursor:pointer}
      .kv-select-tools button[aria-pressed="true"] {background:#205948;border-color:#205948;color:#fff}
      .kv-select-tools small {color:var(--mute,#55665d);font-size:12px}
      .kv-select-active .card[data-editable="true"], .kv-select-active .card[data-editable="true"] .visual {cursor:crosshair;user-select:none}
      .kv-select-active .card[data-editable="true"] .visual {touch-action:none}
      .kv-select-active .card[data-editable="true"] .zoom {display:none}
      .card.kv-picked {position:relative;outline:3px solid #227451;outline-offset:-2px}
      .card.kv-picked::after {content:"✓";display:grid;place-items:center;position:absolute;top:8px;right:8px;width:24px;height:24px;border:2px solid white;border-radius:50%;background:#196045;color:white;font:bold 15px/1 sans-serif;box-shadow:0 1px 4px #16362855;pointer-events:none}
      .kv-pick-box {position:fixed;pointer-events:none;z-index:999;background:#25895924;border:1.5px solid #227451;border-radius:3px;box-sizing:border-box}
      .kv-pick-box[hidden], .kv-select-tools [hidden] {display:none!important}
    `;
    document.head.append(style);
    toolbar.classList.add('kv-select-tools');
    toolbar.innerHTML = '<button type="button" data-select-toggle aria-pressed="false">框选</button><small data-select-count aria-live="polite" hidden></small><button type="button" data-select-clear hidden>清空选择</button><small data-select-tip hidden>拖动框选，点图可加选或取消；按住 Shift 拖动可追加。</small>';
    const toggle = toolbar.querySelector('[data-select-toggle]');
    const count = toolbar.querySelector('[data-select-count]');
    const clearButton = toolbar.querySelector('[data-select-clear]');
    const tip = toolbar.querySelector('[data-select-tip]');
    const box = document.createElement('div');
    box.className = 'kv-pick-box';
    box.setAttribute('aria-hidden', 'true');
    box.hidden = true;
    document.body.append(box);
    let picked = new Set();
    let active = false;
    let drag = null;
    let frame = 0;
    const originalLabels = new WeakMap();
    const cards = () => [...grid.querySelectorAll(cardSelector)];
    function paint() {
      grid.classList.toggle('kv-select-active', active);
      toggle.setAttribute('aria-pressed', String(active));
      count.textContent = '已选 ' + picked.size + ' 件';
      count.hidden = !active;
      tip.hidden = !active;
      clearButton.hidden = !picked.size;
      for (const card of cards()) {
        const chosen = picked.has(card.dataset.reviewId);
        card.classList.toggle('kv-picked', chosen);
        const photo = card.querySelector('button.visual');
        if (!photo) continue;
        if (!originalLabels.has(photo)) originalLabels.set(photo, photo.getAttribute('aria-label'));
        if (active) {
          const title = card.querySelector('h3')?.textContent || card.dataset.reviewId;
          photo.setAttribute('aria-label', '选择 ' + title);
          photo.setAttribute('aria-pressed', String(chosen));
        } else {
          const previous = originalLabels.get(photo);
          if (previous === null) photo.removeAttribute('aria-label');
          else photo.setAttribute('aria-label', previous);
          photo.removeAttribute('aria-pressed');
        }
      }
    }
    function update(next) {
      if (picked.size === next.size && [...next].every(id => picked.has(id))) return;
      picked = next;
      paint();
      onUpdate();
    }
    function stopDrag() {
      if (!drag) return;
      const id = drag.id;
      drag = null;
      cancelAnimationFrame(frame);
      frame = 0;
      box.hidden = true;
      if (grid.hasPointerCapture(id)) grid.releasePointerCapture(id);
    }
    function cancelDrag() {
      if (!drag) return;
      const previous = drag.previous;
      stopDrag();
      update(previous);
    }
    function setMode(value) {
      stopDrag();
      active = value;
      if (!active) picked.clear();
      paint();
      onUpdate();
    }
    function clear() {
      stopDrag();
      update(new Set());
    }
    function refresh() {
      stopDrag();
      const visible = new Set(cards().map(card => card.dataset.reviewId));
      const prevSize = picked.size;
      picked = new Set([...picked].filter(id => visible.has(id)));
      toggle.disabled = !visible.size;
      const wasActive = active;
      if (!visible.size) active = false;
      paint();
      if (prevSize !== picked.size || wasActive !== active) onUpdate();
    }
    function intersect() {
      if (!drag || !drag.moved) return;
      const startX = drag.startPageX - window.scrollX;
      const startY = drag.startPageY - window.scrollY;
      const left = Math.min(startX, drag.x), top = Math.min(startY, drag.y);
      const right = Math.max(startX, drag.x), bottom = Math.max(startY, drag.y);
      Object.assign(box.style, {left:left+'px', top:top+'px', width:(right-left)+'px', height:(bottom-top)+'px'});
      box.hidden = false;
      const next = drag.append ? new Set(drag.previous) : new Set();
      for (const card of cards()) {
        const r = card.getBoundingClientRect();
        if (right > r.left && left < r.right && bottom > r.top && top < r.bottom) next.add(card.dataset.reviewId);
      }
      update(next);
    }
    function autoScroll() {
      frame = 0;
      if (!drag || !drag.moved) return;
      const edge = 45;
      const dy = drag.y < edge ? Math.max(-20, Math.floor((drag.y-edge)/3))
        : drag.y > innerHeight-edge ? Math.min(20, Math.ceil((drag.y-innerHeight+edge)/3)) : 0;
      if (!dy) return;
      const oldY = scrollY;
      window.scrollBy(0, dy);
      if (scrollY !== oldY) {
        intersect();
        frame = requestAnimationFrame(autoScroll);
      }
    }
    function toggleCard(card) {
      if (!card || !grid.contains(card)) return;
      const next = new Set(picked);
      const id = card.dataset.reviewId;
      if (!next.delete(id)) next.add(id);
      update(next);
    }
    toggle.addEventListener('click', () => setMode(!active));
    clearButton.addEventListener('click', clear);
    grid.addEventListener('dragstart', e => { if (active && !e.target.closest(controlSelector)) e.preventDefault(); });
    grid.addEventListener('pointerdown', e => {
      if (!active || !e.isPrimary || e.button !== 0 || e.target.closest(controlSelector)) return;
      if (e.target.closest('.card') && !e.target.closest(cardSelector)) return;
      drag = {id:e.pointerId, startPageX:e.pageX, startPageY:e.pageY, x:e.clientX, y:e.clientY,
              previous:new Set(picked), append:e.shiftKey || e.ctrlKey || e.metaKey, moved:false,
              origin:e.target.closest(cardSelector)};
      grid.setPointerCapture(e.pointerId);
      e.preventDefault();
    });
    grid.addEventListener('pointermove', e => {
      if (!drag || e.pointerId !== drag.id) return;
      drag.x = e.clientX; drag.y = e.clientY;
      if (!drag.moved && Math.hypot(e.pageX-drag.startPageX,e.pageY-drag.startPageY) < 5) return;
      drag.moved = true;
      intersect();
      if (!frame) frame = requestAnimationFrame(autoScroll);
    });
    grid.addEventListener('pointerup', e => {
      if (!drag || e.pointerId !== drag.id) return;
      drag.x = e.clientX; drag.y = e.clientY;
      if (drag.moved) intersect();
      else if (drag.origin && document.elementFromPoint(e.clientX,e.clientY)?.closest(cardSelector) === drag.origin) toggleCard(drag.origin);
      stopDrag();
    });
    grid.addEventListener('pointercancel', e => {if (drag?.id === e.pointerId) cancelDrag();});
    grid.addEventListener('lostpointercapture', e => {if (drag?.id === e.pointerId) cancelDrag();});
    grid.addEventListener('click', e => {
      if (!active || e.target.closest(controlSelector)) return;
      const card = e.target.closest(cardSelector);
      if (!card) return;
      if (e.detail === 0) toggleCard(card);
      e.preventDefault();
      e.stopPropagation();
    }, true);
    window.addEventListener('blur', cancelDrag);
    window.addEventListener('resize', cancelDrag);
    window.addEventListener('scroll', intersect, {passive:true});
    document.addEventListener('keydown', e => {
      if (e.key !== 'Escape' || !active || document.querySelector('dialog[open]')) return;
      setMode(false);
    });
    refresh();
    return {ids:() => [...picked], clear, refresh};
  }
  window.KVSelection = {mount};
})();
