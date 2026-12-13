import test from "node:test";
import assert from "node:assert/strict";
import { createImageOutputs } from "../lib/download.js";

const image = (filename, data) => ({ filename, blob: new Blob([data]) });

test("same file twice gets separate outputs; replacing either leaves a prior save snapshot intact", async () => {
  const { items, put } = createImageOutputs();
  const file = { name: "same.png" };
  const a = { file }, b = { file };
  put(a, image("same.png", "red"));
  put(b, image("same.png", "blue"));
  const snapshot = [...items];
  put(b, image("same.png", "azure"));
  put(a, image("same.png", "crimson"));
  assert.deepEqual(items.map((o) => o.filename), ["same.png", "same (1).png"]);
  assert.deepEqual(await Promise.all(items.map((o) => o.blob.text())), ["crimson", "azure"]);
  assert.deepEqual(await Promise.all(snapshot.map((o) => o.blob.text())), ["red", "blue"]);
});

test("formats, watermark and crop coexist with other inputs bearing the same generated names", () => {
  const { items, put } = createImageOutputs();
  const a = {};
  for (const name of ["a.png", "a.jpg", "a_wm.png", "a_crop.png"]) put(a, image(name, "one"));
  put({}, image("a_wm.png", "two"));
  put({}, image("a_crop.png", "three"));
  put(a, image("a_wm.png", "new watermark"));
  assert.deepEqual(items.map((o) => o.filename),
    ["a.png", "a.jpg", "a_wm.png", "a_crop.png", "a_wm (1).png", "a_crop (1).png"]);
});

test("suffixes skip occupied names, including case and canonical Unicode variations", () => {
  const { put } = createImageOutputs();
  const names = ["é.2.png", "É.2 (1).png", "e\u0301.2.png", "é.2.png", "É.2 (2).png"];
  assert.deepEqual(names.map((n) => put({}, image(n, n)).filename),
    ["é.2.png", "É.2 (1).png", "e\u0301.2 (2).png", "é.2 (3).png", "É.2 (2) (1).png"]);
});

test("allocations are page-local and do not drop extensionless or dot names", () => {
  for (let page = 0; page < 2; page++) {
    const { put } = createImageOutputs();
    for (const name of [".hidden", "image"]) {
      assert.equal(put({}, image(name, "")).filename, name);
      assert.equal(put({}, image(name, "")).filename, name + " (1)");
    }
  }
});
