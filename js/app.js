(function () {
  'use strict';

  const isLocalFile = window.location.protocol === 'file:';
  const { createTodoStore, STORAGE_KEY } = window.TodoStore;
  const localStore = createTodoStore();

  let activeFilter = 'all';
  let authMode = 'login';
  let currentUser = null;
  let serverTasks = [];
  let lastAddedId = null;
  let isSubmittingTask = false;

  const elements = {
    date: document.getElementById('current-date'),
    progress: document.getElementById('task-progress'),
    accountBar: document.getElementById('account-bar'),
    accountName: document.getElementById('account-name'),
    logoutBtn: document.getElementById('logout-btn'),
    authSection: document.getElementById('auth-section'),
    authTabs: Array.from(document.querySelectorAll('.auth-tab')),
    authForm: document.getElementById('auth-form'),
    authUsername: document.getElementById('auth-username'),
    authPassword: document.getElementById('auth-password'),
    authError: document.getElementById('auth-error'),
    authSubmit: document.getElementById('auth-submit'),
    workspaceView: document.getElementById('workspace-view'),
    form: document.getElementById('task-form'),
    input: document.getElementById('task-input'),
    submitBtn: document.querySelector('#task-form .composer-submit'),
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

  async function apiRequest(url, options = {}) {
    const response = await fetch(url, {
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        ...(options.headers || {}),
      },
      ...options,
    });

    let data = {};
    try {
      data = await response.json();
    } catch {
      data = {};
    }

    if (!response.ok) {
      const error = new Error(data.error || 'Ошибка запроса к серверу');
      error.status = response.status;
      throw error;
    }
    return data;
  }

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

  function setValidationMessage(message) {
    elements.error.textContent = message;
    elements.input.classList.toggle('has-error', Boolean(message));
  }

  function setAuthMode(mode) {
    authMode = mode;
    elements.authError.textContent = '';
    elements.authTabs.forEach((tab) => {
      const isSelected = tab.dataset.authMode === mode;
      tab.classList.toggle('is-active', isSelected);
      tab.setAttribute('aria-selected', String(isSelected));
    });
    elements.authPassword.setAttribute(
      'autocomplete',
      mode === 'register' ? 'new-password' : 'current-password'
    );
    elements.authSubmit.textContent = mode === 'register' ? 'Создать аккаунт' : 'Войти';
  }

  function getActiveTasks() {
    if (isLocalFile) {
      return localStore.getTasks('all');
    }
    return serverTasks;
  }

  function render() {
    const authenticated = isLocalFile || Boolean(currentUser);
    elements.authSection.hidden = authenticated;
    elements.workspaceView.hidden = !authenticated;
    elements.progress.hidden = !authenticated;
    elements.accountBar.hidden = isLocalFile || !currentUser;

    if (currentUser) {
      elements.accountName.textContent = `@${currentUser.username}`;
    }

    if (!authenticated) {
      return;
    }

    const allTasks = getActiveTasks();
    const completedCount = allTasks.reduce((acc, task) => acc + (task.completed ? 1 : 0), 0);
    const counts = {
      all: allTasks.length,
      active: allTasks.length - completedCount,
      completed: completedCount,
    };

    const visibleTasks = allTasks.filter((task) => {
      if (activeFilter === 'active') return !task.completed;
      if (activeFilter === 'completed') return task.completed;
      return true;
    });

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

  function handleSessionExpired() {
    currentUser = null;
    serverTasks = [];
    setAuthMode('login');
    elements.authError.textContent = 'Сессия истекла. Войдите снова.';
    render();
  }

  async function loadServerSession() {
    let loadError = '';
    try {
      const meData = await apiRequest('/api/auth/me');
      currentUser = meData.user;
      const tasksData = await apiRequest('/api/tasks');
      serverTasks = tasksData.tasks || [];
    } catch (err) {
      currentUser = null;
      serverTasks = [];
      if (err.status !== 401) {
        loadError = 'Не удалось связаться с сервером. Попробуйте обновить страницу.';
      }
    }
    render();
    if (loadError) {
      elements.authError.textContent = loadError;
    }
  }

  async function handleAuthSubmit(event) {
    event.preventDefault();
    const username = elements.authUsername.value.trim();
    const password = elements.authPassword.value;

    if (!username || !password) {
      elements.authError.textContent = 'Заполните логин и пароль.';
      return;
    }

    elements.authError.textContent = '';
    elements.authSubmit.disabled = true;

    const endpoint = authMode === 'register' ? '/api/auth/register' : '/api/auth/login';
    try {
      const data = await apiRequest(endpoint, {
        method: 'POST',
        body: JSON.stringify({ username, password }),
      });
      currentUser = data.user;
      elements.authPassword.value = '';
      const tasksData = await apiRequest('/api/tasks');
      serverTasks = tasksData.tasks || [];
      activeFilter = 'all';
      render();
      elements.input.focus();
    } catch (err) {
      elements.authError.textContent = err.message;
    } finally {
      elements.authSubmit.disabled = false;
    }
  }

  async function handleLogout() {
    try {
      await apiRequest('/api/auth/logout', { method: 'POST', body: '{}' });
    } catch {
      // Ignore network errors during logout cleanup
    }
    currentUser = null;
    serverTasks = [];
    activeFilter = 'all';
    setAuthMode('login');
    render();
    elements.authUsername.focus();
  }

  async function handleFormSubmit(event) {
    event.preventDefault();
    if (isSubmittingTask) {
      return;
    }
    const rawValue = elements.input.value;
    if (!rawValue.trim()) {
      setValidationMessage('Введите текст задачи перед добавлением.');
      elements.input.focus();
      return;
    }

    if (isLocalFile) {
      const created = localStore.addTask(rawValue);
      if (created) {
        lastAddedId = created.id;
        elements.input.value = '';
        setValidationMessage('');
        if (activeFilter === 'completed') activeFilter = 'all';
        render();
        elements.input.focus();
      }
      return;
    }

    isSubmittingTask = true;
    elements.submitBtn.disabled = true;
    try {
      const data = await apiRequest('/api/tasks', {
        method: 'POST',
        body: JSON.stringify({ title: rawValue.trim() }),
      });
      lastAddedId = data.task.id;
      serverTasks = [data.task, ...serverTasks];
      elements.input.value = '';
      setValidationMessage('');
      if (activeFilter === 'completed') {
        activeFilter = 'all';
      }
      render();
      elements.input.focus();
    } catch (err) {
      if (err.status === 401) {
        handleSessionExpired();
      } else {
        setValidationMessage(err.message);
      }
    } finally {
      isSubmittingTask = false;
      elements.submitBtn.disabled = false;
    }
  }

  async function handleTaskListChange(event) {
    const checkbox = event.target.closest('.task-checkbox');
    if (!checkbox) return;
    const item = checkbox.closest('.task-item');
    if (!item) return;

    const id = item.dataset.id;
    if (isLocalFile) {
      localStore.toggleTask(id);
      render();
      return;
    }

    const existing = serverTasks.find((t) => t.id === id);
    if (!existing) return;

    try {
      const data = await apiRequest(`/api/tasks/${encodeURIComponent(id)}`, {
        method: 'PATCH',
        body: JSON.stringify({ completed: !existing.completed }),
      });
      serverTasks = serverTasks.map((t) => (t.id === id ? data.task : t));
      setValidationMessage('');
      render();
    } catch (err) {
      if (err.status === 401) {
        handleSessionExpired();
      } else {
        setValidationMessage(err.message);
        render();
      }
    }
  }

  async function handleTaskListClick(event) {
    const deleteBtn = event.target.closest('.task-delete');
    if (!deleteBtn) return;
    const item = deleteBtn.closest('.task-item');
    if (!item) return;

    const id = item.dataset.id;
    if (isLocalFile) {
      localStore.deleteTask(id);
      render();
      return;
    }

    try {
      await apiRequest(`/api/tasks/${encodeURIComponent(id)}`, { method: 'DELETE' });
      serverTasks = serverTasks.filter((t) => t.id !== id);
      setValidationMessage('');
      render();
    } catch (err) {
      if (err.status === 401) {
        handleSessionExpired();
      } else {
        setValidationMessage(err.message);
      }
    }
  }

  function handleFilterClick(event) {
    const tab = event.target.closest('.filter-tab');
    if (!tab) return;
    const nextFilter = tab.dataset.filter;
    if (nextFilter && nextFilter !== activeFilter) {
      activeFilter = nextFilter;
      render();
    }
  }

  async function handleClearCompleted() {
    if (isLocalFile) {
      localStore.clearCompleted();
      render();
      return;
    }

    try {
      await apiRequest('/api/tasks/completed', { method: 'DELETE' });
      serverTasks = serverTasks.filter((t) => !t.completed);
      setValidationMessage('');
      render();
    } catch (err) {
      if (err.status === 401) {
        handleSessionExpired();
      } else {
        setValidationMessage(err.message);
      }
    }
  }

  function bindEvents() {
    elements.authTabs.forEach((tab) => {
      tab.addEventListener('click', () => setAuthMode(tab.dataset.authMode));
    });
    elements.authForm.addEventListener('submit', handleAuthSubmit);
    elements.logoutBtn.addEventListener('click', handleLogout);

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

    if (isLocalFile) {
      window.addEventListener('storage', (event) => {
        if (event.key === STORAGE_KEY) {
          localStore.reload();
          render();
        }
      });
    }
  }

  renderDate();
  bindEvents();

  if (isLocalFile) {
    render();
  } else {
    setAuthMode('login');
    loadServerSession();
  }
})();
