const test = require('node:test');
const assert = require('node:assert/strict');
const { createTodoStore, loadTasks, saveTasks, STORAGE_KEY } = require('../js/store.js');

function createMemoryStorage(initialData = {}) {
  const map = new Map(Object.entries(initialData));
  return {
    getItem(key) {
      return map.has(key) ? map.get(key) : null;
    },
    setItem(key, value) {
      map.set(key, String(value));
    },
    removeItem(key) {
      map.delete(key);
    },
  };
}

test('addTask trims title, creates active task, and persists to storage', () => {
  const storage = createMemoryStorage();
  const store = createTodoStore({ storage });

  const task = store.addTask('  Купить кофе  ');
  assert.ok(task);
  assert.equal(task.title, 'Купить кофе');
  assert.equal(task.completed, false);

  const reloaded = createTodoStore({ storage });
  const tasks = reloaded.getTasks();
  assert.equal(tasks.length, 1);
  assert.equal(tasks[0].title, 'Купить кофе');
  assert.equal(tasks[0].completed, false);
});

test('addTask ignores empty or whitespace-only titles', () => {
  const storage = createMemoryStorage();
  const store = createTodoStore({ storage });

  assert.equal(store.addTask(''), null);
  assert.equal(store.addTask('   \t\n '), null);
  assert.equal(store.getTasks().length, 0);
});

test('toggleTask updates completion state and persists across reload', () => {
  const storage = createMemoryStorage();
  const store = createTodoStore({ storage });

  const task = store.addTask('Написать отчёт');
  const toggled = store.toggleTask(task.id);
  assert.equal(toggled.completed, true);

  const reloaded = createTodoStore({ storage });
  assert.equal(reloaded.getTasks()[0].completed, true);

  reloaded.toggleTask(task.id);
  assert.equal(reloaded.getTasks()[0].completed, false);
});

test('deleteTask removes task and persists deletion', () => {
  const storage = createMemoryStorage();
  const store = createTodoStore({ storage });

  const first = store.addTask('Первая');
  const second = store.addTask('Вторая');

  assert.equal(store.deleteTask(first.id), true);
  assert.equal(store.deleteTask('missing-id'), false);

  const reloaded = createTodoStore({ storage });
  const tasks = reloaded.getTasks();
  assert.equal(tasks.length, 1);
  assert.equal(tasks[0].id, second.id);
});

test('clearCompleted removes only completed tasks and reports counts accurately', () => {
  const storage = createMemoryStorage();
  const store = createTodoStore({ storage });

  const a = store.addTask('Задача А');
  const b = store.addTask('Задача Б');
  store.toggleTask(a.id);

  assert.deepEqual(store.getCounts(), { all: 2, active: 1, completed: 1 });
  assert.equal(store.getTasks('active').length, 1);
  assert.equal(store.getTasks('completed').length, 1);

  const removed = store.clearCompleted();
  assert.equal(removed, 1);
  assert.deepEqual(store.getCounts(), { all: 1, active: 1, completed: 0 });
  assert.equal(store.getTasks()[0].id, b.id);
});

test('loadTasks gracefully handles corrupted or invalid storage payloads', () => {
  const badJsonStorage = createMemoryStorage({ [STORAGE_KEY]: '{broken-json' });
  assert.deepEqual(loadTasks(badJsonStorage), []);

  const mixedStorage = createMemoryStorage({
    [STORAGE_KEY]: JSON.stringify([
      null,
      { id: '1', title: '   ' },
      { id: '2', title: '  Валидная задача ', completed: 1 },
    ]),
  });

  const tasks = loadTasks(mixedStorage);
  assert.equal(tasks.length, 1);
  assert.equal(tasks[0].id, '2');
  assert.equal(tasks[0].title, 'Валидная задача');
  assert.equal(tasks[0].completed, true);
});

test('saveTasks returns false when storage throws', () => {
  const throwingStorage = {
    getItem() {
      return null;
    },
    setItem() {
      throw new Error('QuotaExceededError');
    },
  };

  assert.equal(saveTasks(throwingStorage, []), false);
});
