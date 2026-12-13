import test from "node:test";
import assert from "node:assert/strict";
import { bindFolderSave } from "../lib/download.js";

function useWindow(t, api) {
  const old = globalThis.window;
  t.after(() => {
    if (old === undefined) delete globalThis.window;
    else globalThis.window = old;
  });
  globalThis.window = api;
}

function mount() {
  let status = "";
  const button = {
    disabled: false,
    addEventListener(name, fn) { assert.equal(name, "click"); this.click = fn; },
  };
  const err = { textContent: "" };
  const items = ["a", "b"].map((filename) => ({ filename, blob: new Blob([filename]) }));
  const view = { current: true, button, err, items, get status() { return status; } };
  bindFolderSave(button, err, {
    getItems: () => items, setStatus: (s) => { status = s; }, stale: () => !view.current,
  });
  return view;
}

function folder(accept) {
  return {
    async getFileHandle(name, options) {
      if (!options?.create) throw new DOMException("new", "NotFoundError");
      return {
        async createWritable() {
          return { async write() { await accept(name); }, async close() {}, async abort() {} };
        },
      };
    },
  };
}

test("folder save counts only committed files; retry clears its own error; cancellation supersedes success", async (t) => {
  const view = mount();
  const { button, err } = view;
  let mode = "partial";
  useWindow(t, {
    showDirectoryPicker: async () => {
      if (mode === "cancel") throw new DOMException("cancel", "AbortError");
      return folder((name) => {
        if (mode === "partial" && name === "b") throw new DOMException("full", "QuotaExceededError");
      });
    },
  });
  await button.click();
  assert.match(view.status, /1\/2/);
  assert.match(err.textContent, /空间不足/);
  assert.equal(button.disabled, false);
  mode = "retry";
  await button.click();
  assert.match(view.status, /已保存 2/);
  assert.equal(err.textContent, "");
  err.textContent = "其他任务提示";
  mode = "cancel";
  await button.click();
  assert.match(view.status, /已取消/);
  assert.equal(err.textContent, "其他任务提示");
});

test("one pending folder picker takes a snapshot, ignores duplicate clicks and stops on navigation", async (t) => {
  const view = mount();
  const saved = [];
  let confirm, picks = 0;
  const dir = folder((name) => saved.push(name));
  useWindow(t, {
    showDirectoryPicker: () => new Promise((resolve) => { picks++; confirm = resolve; }),
  });
  const first = view.button.click();
  view.items.pop();
  await view.button.click();
  assert.equal(picks, 1);
  confirm(dir);
  await first;
  assert.deepEqual(saved, ["a", "b"]);
  const second = view.button.click();
  view.current = false;
  confirm(dir);
  await second;
  assert.deepEqual(saved, ["a", "b"]);
  view.current = true;
  view.items.length = 0;
  await view.button.click();
  assert.equal(picks, 2);
});

test("picker errors do not hide unrelated messages after a retry or change another page", async (t) => {
  const view = mount();
  let navigate = false;
  useWindow(t, {
    showDirectoryPicker: async () => {
      if (navigate) view.current = false;
      throw new DOMException("denied", "NotAllowedError");
    },
  });
  await view.button.click();
  assert.match(view.err.textContent, /denied/);
  assert.match(view.status, /0\/2/);
  view.err.textContent = "其他任务提示";
  navigate = true;
  await view.button.click();
  assert.equal(view.err.textContent, "其他任务提示");
  assert.equal(view.button.disabled, false);
});
