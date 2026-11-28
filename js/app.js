(function () {
  'use strict';

  const { createTodoStore, STORAGE_KEY } = window.TodoStore;
  const store = createTodoStore();

  let activeFilter = 'all';
  let lastAddedId = null;

  const elements = {
    date: document.getElementById('current-date'),
    progress: document.getElementById('task-progress'),
    form: document.getElementById('task-form'),
    input: document.getElementById('task-input'),
    error: document.getElementById('composer-error'),
    filterTabs: Array.from(document.querySelectorAll('.filter-tab')),
    countNodes: {
      all: document.querySelector('[data-count="all"]'),
      active: document.querySelector('[data-count="active"]'),
      completed: document.querySelector('[data-count="completed"]'),
    },
    clearCompletedBtn: document.getElementById('clear-completed-btn'),
    taskList: document.getElementById('task-list'),
    emptyState: document.getElementById('empty-state'),
    emptyTitle: document.getElementById('empty-title'),
    emptySubtitle: document.getElementById('empty-subtitle'),
  };

  const EMPTY_MESSAGES = {
    all: {
      title: 'Список пока пуст',
      subtitle: 'Добавьте первую задачу выше — она сохранится автоматически.',
    },
    active: {
      title: 'Активных задач нет',
      subtitle: 'Все задачи выполнены или список ещё не заполнен.',
    },
    completed: {
      title: 'Выполненных задач нет',
      subtitle: 'Отметьте любую задачу галочкой, чтобы перенести её сюда.',
    },
  };

  /**
   * Render today's date in Russian in the header.
   */
  function renderDate() {
    const now = new Date();
    const isoDate = [
      now.getFullYear(),
      String(now.getMonth() + 1).padStart(2, '0'),
      String(now.getDate()).padStart(2, '0'),
    ].join('-');

    elements.date.setAttribute('datetime', isoDate);
    try {
      const formatted = new Intl.DateTimeFormat('ru-RU', {
        weekday: 'long',
        day: 'numeric',
        month: 'long',
      }).format(now);
      elements.date.textContent = formatted;
    } catch {
      elements.date.textContent = isoDate;
    }
  }

  /**
   * Create the SVG checkmark element for a task checkbox.
   * @returns {SVGSVGElement}
   */
  function createCheckmarkIcon() {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('class', 'task-check-icon');
    svg.setAttribute('viewBox', '0 0 14 14');
    svg.setAttribute('aria-hidden', 'true');

    const path = document.createElementNS(svgNS, 'path');
    path.setAttribute('d', 'M2.5 7.2L5.6 10.3L11.5 3.8');
    svg.appendChild(path);
    return svg;
  }

  /**
   * Create the SVG delete icon element.
   * @returns {SVGSVGElement}
   */
  function createDeleteIcon() {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('width', '15');
    svg.setAttribute('height', '15');
    svg.setAttribute('viewBox', '0 0 16 16');
    svg.setAttribute('fill', 'none');
    svg.setAttribute('aria-hidden', 'true');

    const path = document.createElementNS(svgNS, 'path');
    path.setAttribute('d', 'M4 4L12 12M12 4L4 12');
    path.setAttribute('stroke', 'currentColor');
    path.setAttribute('stroke-width', '1.6');
    path.setAttribute('stroke-linecap', 'round');
    svg.appendChild(path);
    return svg;
  }

  /**
   * Build a DOM node for a single task item.
   * @param {{ id: string, title: string, completed: boolean }} task
   * @returns {HTMLLIElement}
   */
  function createTaskElement(task) {
    const item = document.createElement('li');
    item.className = 'task-item';
    item.dataset.id = task.id;
    if (task.completed) {
      item.classList.add('is-completed');
    }
    if (task.id === lastAddedId) {
      item.classList.add('is-entering');
    }

    const inputId = `task-checkbox-${task.id}`;

    const toggleWrap = document.createElement('label');
    toggleWrap.className = 'task-toggle';

    const checkbox = document.createElement('input');
    checkbox.type = 'checkbox';
    checkbox.className = 'task-checkbox';
    checkbox.id = inputId;
    checkbox.checked = task.completed;
    checkbox.setAttribute(
      'aria-label',
      task.completed
        ? `Отметить задачу «${task.title}» как невыполненную`
        : `Отметить задачу «${task.title}» как выполненную`
    );

    const checkboxBox = document.createElement('span');
    checkboxBox.className = 'task-checkbox-box';
    checkboxBox.setAttribute('aria-hidden', 'true');
    checkboxBox.appendChild(createCheckmarkIcon());

    toggleWrap.append(checkbox, checkboxBox);

    const label = document.createElement('label');
    label.className = 'task-label';
    label.setAttribute('for', inputId);
    label.textContent = task.title;

    const deleteBtn = document.createElement('button');
    deleteBtn.type = 'button';
    deleteBtn.className = 'task-delete';
    deleteBtn.setAttribute('aria-label', `Удалить задачу «${task.title}»`);
    deleteBtn.title = 'Удалить задачу';
    deleteBtn.appendChild(createDeleteIcon());

    item.append(toggleWrap, label, deleteBtn);
    return item;
  }

  /**
   * Show or clear inline validation feedback in the composer.
   * @param {string} message
   */
  function setValidationMessage(message) {
    elements.error.textContent = message;
    elements.input.classList.toggle('has-error', Boolean(message));
  }

  /**
   * Render counts, filter buttons, tasks, and empty states.
   */
  function render() {
    const counts = store.getCounts();
    const visibleTasks = store.getTasks(activeFilter);

    elements.progress.textContent = `${counts.completed} из ${counts.all} выполнено`;
    elements.countNodes.all.textContent = String(counts.all);
    elements.countNodes.active.textContent = String(counts.active);
    elements.countNodes.completed.textContent = String(counts.completed);

    elements.clearCompletedBtn.hidden = counts.completed === 0;

    elements.filterTabs.forEach((tab) => {
      const isSelected = tab.dataset.filter === activeFilter;
      tab.classList.toggle('is-active', isSelected);
      tab.setAttribute('aria-selected', String(isSelected));
    });

    const fragment = document.createDocumentFragment();
    visibleTasks.forEach((task) => {
      fragment.appendChild(createTaskElement(task));
    });
    elements.taskList.replaceChildren(fragment);
    lastAddedId = null;

    if (visibleTasks.length === 0) {
      const message = EMPTY_MESSAGES[activeFilter] || EMPTY_MESSAGES.all;
      elements.emptyTitle.textContent = message.title;
      elements.emptySubtitle.textContent = message.subtitle;
      elements.emptyState.hidden = false;
    } else {
      elements.emptyState.hidden = true;
    }
  }

  function handleFormSubmit(event) {
    event.preventDefault();
    const rawValue = elements.input.value;
    if (!rawValue.trim()) {
      setValidationMessage('Введите текст задачи перед добавлением.');
      elements.input.focus();
      return;
    }

    const created = store.addTask(rawValue);
    if (created) {
      lastAddedId = created.id;
      elements.input.value = '';
      setValidationMessage('');
      if (activeFilter === 'completed') {
        activeFilter = 'all';
      }
      render();
      elements.input.focus();
    }
  }

  function handleTaskListChange(event) {
    const checkbox = event.target.closest('.task-checkbox');
    if (!checkbox) {
      return;
    }
    const item = checkbox.closest('.task-item');
    if (!item) {
      return;
    }
    store.toggleTask(item.dataset.id);
    render();
  }

  function handleTaskListClick(event) {
    const deleteBtn = event.target.closest('.task-delete');
    if (!deleteBtn) {
      return;
    }
    const item = deleteBtn.closest('.task-item');
    if (!item) {
      return;
    }
    store.deleteTask(item.dataset.id);
    render();
  }

  function handleFilterClick(event) {
    const tab = event.target.closest('.filter-tab');
    if (!tab) {
      return;
    }
    const nextFilter = tab.dataset.filter;
    if (nextFilter && nextFilter !== activeFilter) {
      activeFilter = nextFilter;
      render();
    }
  }

  function handleClearCompleted() {
    store.clearCompleted();
    render();
  }

  function bindEvents() {
    elements.form.addEventListener('submit', handleFormSubmit);
    elements.input.addEventListener('input', () => {
      if (elements.error.textContent) {
        setValidationMessage('');
      }
    });

    elements.taskList.addEventListener('change', handleTaskListChange);
    elements.taskList.addEventListener('click', handleTaskListClick);

    elements.filterTabs.forEach((tab) => {
      tab.addEventListener('click', handleFilterClick);
    });

    elements.clearCompletedBtn.addEventListener('click', handleClearCompleted);

    window.addEventListener('storage', (event) => {
      if (event.key === STORAGE_KEY) {
        store.reload();
        render();
      }
    });
  }

  renderDate();
  bindEvents();
  render();
})();
