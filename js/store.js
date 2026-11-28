(function (root, factory) {
  if (typeof module === 'object' && module.exports) {
    module.exports = factory();
  } else {
    root.TodoStore = factory();
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const STORAGE_KEY = 'todo-ledger.tasks.v1';

  /**
   * Generate a unique task identifier.
   * @returns {string}
   */
  function generateId() {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
    return `task-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  }

  /**
   * Normalize and validate a raw task object loaded from storage.
   * @param {unknown} item
   * @returns {{ id: string, title: string, completed: boolean, createdAt: number } | null}
   */
  function normalizeTask(item) {
    if (!item || typeof item !== 'object') {
      return null;
    }

    const title = typeof item.title === 'string' ? item.title.trim() : '';
    if (!title) {
      return null;
    }

    return {
      id: typeof item.id === 'string' && item.id.trim() ? item.id : generateId(),
      title,
      completed: Boolean(item.completed),
      createdAt: typeof item.createdAt === 'number' && Number.isFinite(item.createdAt)
        ? item.createdAt
        : Date.now(),
    };
  }

  /**
   * Read tasks safely from a Storage-compatible object.
   * @param {Storage | null | undefined} storage
   * @param {string} [storageKey]
   * @returns {Array<{ id: string, title: string, completed: boolean, createdAt: number }>}
   */
  function loadTasks(storage, storageKey = STORAGE_KEY) {
    if (!storage || typeof storage.getItem !== 'function') {
      return [];
    }

    try {
      const raw = storage.getItem(storageKey);
      if (!raw) {
        return [];
      }
      const parsed = JSON.parse(raw);
      if (!Array.isArray(parsed)) {
        return [];
      }
      return parsed.map(normalizeTask).filter(Boolean);
    } catch {
      return [];
    }
  }

  /**
   * Persist tasks safely to a Storage-compatible object.
   * @param {Storage | null | undefined} storage
   * @param {Array<{ id: string, title: string, completed: boolean, createdAt: number }>} tasks
   * @param {string} [storageKey]
   * @returns {boolean}
   */
  function saveTasks(storage, tasks, storageKey = STORAGE_KEY) {
    if (!storage || typeof storage.setItem !== 'function') {
      return false;
    }

    try {
      storage.setItem(storageKey, JSON.stringify(tasks));
      return true;
    } catch {
      return false;
    }
  }

  /**
   * Create a task store backed by a Storage implementation.
   * @param {{ storage?: Storage | null, storageKey?: string }} [options]
   */
  function createTodoStore(options = {}) {
    const storage =
      options.storage !== undefined
        ? options.storage
        : typeof window !== 'undefined'
          ? window.localStorage
          : null;
    const storageKey = options.storageKey || STORAGE_KEY;

    let tasks = loadTasks(storage, storageKey);

    function persist() {
      return saveTasks(storage, tasks, storageKey);
    }

    function reload() {
      tasks = loadTasks(storage, storageKey);
      return getTasks('all');
    }

    function addTask(rawTitle) {
      const title = typeof rawTitle === 'string' ? rawTitle.trim() : '';
      if (!title) {
        return null;
      }

      const task = {
        id: generateId(),
        title,
        completed: false,
        createdAt: Date.now(),
      };

      tasks = [task, ...tasks];
      persist();
      return { ...task };
    }

    function toggleTask(id) {
      let updated = null;
      tasks = tasks.map((task) => {
        if (task.id !== id) {
          return task;
        }
        updated = { ...task, completed: !task.completed };
        return updated;
      });

      if (updated) {
        persist();
        return { ...updated };
      }
      return null;
    }

    function deleteTask(id) {
      const prevLength = tasks.length;
      tasks = tasks.filter((task) => task.id !== id);
      if (tasks.length === prevLength) {
        return false;
      }
      persist();
      return true;
    }

    function clearCompleted() {
      const prevLength = tasks.length;
      tasks = tasks.filter((task) => !task.completed);
      const removedCount = prevLength - tasks.length;
      if (removedCount > 0) {
        persist();
      }
      return removedCount;
    }

    function getTasks(filter = 'all') {
      let filtered = tasks;
      if (filter === 'active') {
        filtered = tasks.filter((task) => !task.completed);
      } else if (filter === 'completed') {
        filtered = tasks.filter((task) => task.completed);
      }
      return filtered.map((task) => ({ ...task }));
    }

    function getCounts() {
      const total = tasks.length;
      const completed = tasks.reduce((acc, task) => acc + (task.completed ? 1 : 0), 0);
      return {
        all: total,
        active: total - completed,
        completed,
      };
    }

    return {
      addTask,
      toggleTask,
      deleteTask,
      clearCompleted,
      getTasks,
      getCounts,
      reload,
    };
  }

  return {
    STORAGE_KEY,
    loadTasks,
    saveTasks,
    createTodoStore,
  };
});
