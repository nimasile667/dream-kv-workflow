(() => {
  'use strict';

  const style = document.createElement('style');
  style.textContent = `
    .kv-column-bar {
      display: grid;
      align-items: stretch;
      margin: 0 0 7px;
    }
    .kv-column-bar[hidden] { display: none }
    .kv-column-cell {
      min-width: 0;
      display: flex;
      align-items: center;
      flex-wrap: wrap;
      gap: 4px;
      padding: 5px 7px;
      border-radius: 7px;
      background: #eceee6;
    }
    .kv-column-name {
      color: var(--mute, #5c645e);
      font-weight: 650;
      font-size: 12px;
      margin-right: auto;
      white-space: nowrap;
    }
    .kv-column-action {
      font-size: 12px;
      line-height: 1.4;
      padding: 4px 7px;
      min-height: 27px;
      white-space: nowrap;
      background: var(--panel, #fffefa);
      border: 1px solid var(--line, #dcded3);
      border-radius: 5px;
    }
    .kv-column-action[data-column-choice="approved"] { color: var(--green, #185946) }
    .kv-column-action[data-column-choice="rejected"] { color: var(--red, #953d2e) }
    .kv-column-action[data-column-choice="approved"]:hover:not(:disabled) { background: var(--soft, #e4efe5) }
    .kv-column-action[data-column-choice="rejected"]:hover:not(:disabled) { background: var(--rose, #faeae4) }
    @media(max-width:720px) {
      .kv-column-cell { padding: 4px; gap: 3px }
      .kv-column-action { padding: 4px; min-height: 30px }
    }
  `;
  document.head.append(style);

  function mount({grid, bar, onApply}) {
    bar.classList.add('kv-column-bar');
    bar.setAttribute('role', 'group');
    bar.setAttribute('aria-label', '整列审核');

    function collect() {
      const columns = [];
      for (const card of grid.querySelectorAll('.card[data-review-id]')) {
        const rect = card.getBoundingClientRect();
        if (!rect.width || !rect.height) continue;
        let column = columns.find(c => Math.abs(c.left - rect.left) < 2);
        if (!column) {
          column = {left: rect.left, ids: []};
          columns.push(column);
        }
        if (card.dataset.editable === 'true') column.ids.push(card.dataset.reviewId);
      }
      return columns.sort((a,b) => a.left - b.left);
    }

    function controls(number) {
      const name = '第' + number + '列';
      const cell = document.createElement('div');
      cell.className = 'kv-column-cell';
      cell.setAttribute('role', 'group');
      cell.setAttribute('aria-label', name);
      const title = document.createElement('span');
      title.className = 'kv-column-name';
      title.textContent = name;
      cell.append(title);
      for (const [choice, text] of [['approved','通过'], ['rejected','不通过']]) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'kv-column-action';
        button.dataset.columnNumber = number;
        button.dataset.columnChoice = choice;
        button.textContent = text;
        button.setAttribute('aria-label', name + text);
        cell.append(button);
      }
      return cell;
    }

    function refresh() {
      const columns = collect();
      bar.hidden = !columns.some(c => c.ids.length);
      if (bar.hidden) return;
      const layout = getComputedStyle(grid);
      bar.style.gridTemplateColumns = layout.gridTemplateColumns;
      bar.style.columnGap = layout.columnGap;
      while (bar.children.length > columns.length) bar.lastElementChild.remove();
      columns.forEach((column,index) => {
        let cell = bar.children[index];
        if (!cell) {
          cell = controls(index + 1);
          bar.append(cell);
        }
        for (const button of cell.querySelectorAll('button')) {
          button.disabled = column.ids.length === 0;
          button.title = button.getAttribute('aria-label') + '（本页可审核 ' + column.ids.length + ' 件）';
        }
      });
    }

    bar.addEventListener('click', event => {
      const button = event.target.closest('button[data-column-choice]');
      if (!button || !bar.contains(button) || button.disabled) return;
      const number = Number(button.dataset.columnNumber);
      const column = collect()[number - 1];
      if (column && column.ids.length) {
        onApply(column.ids, button.dataset.columnChoice, '第' + number + '列');
      }
    });
    const observer = new ResizeObserver(refresh);
    observer.observe(grid);
    refresh();
    return {refresh};
  }

  window.KVColumns = {mount};
})();

