import { AppError, friendlyError } from "./errors.js";

export function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}

/** File System Access API 在 Chromium 系浏览器可用；其他浏览器回退到打包下载。 */
export function supportsFileSystemAccess() {
  return typeof window !== "undefined" && typeof window.showDirectoryPicker === "function";
}

export async function pickOutputDirectory() {
  if (!supportsFileSystemAccess()) {
    throw new AppError("保存失败", "当前浏览器不支持直接保存到文件夹，请使用打包下载");
  }
  try {
    return await window.showDirectoryPicker({ mode: "readwrite" });
  } catch (e) {
    if (e && e.name === "AbortError") throw new AppError("保存失败", "已取消选择");
    throw new AppError("保存失败", `无法打开文件夹选择器: ${e && e.message ? e.message : e}`);
  }
}

export async function writeBlobToDirectory(dirHandle, blob, filename) {
  const fileHandle = await dirHandle.getFileHandle(filename, { create: true });
  const writable = await fileHandle.createWritable();
  try {
    await writable.write(blob);
    await writable.close();
  } catch (error) {
    // close 会提交暂存内容，不能在写入中断时调用；关闭失败也保留原始异常。
    try {
      await writable.abort();
    } catch {
      // 浏览器可能已中止流。不得按文件名清理，以免误删别的任务的产物。
    }
    throw error;
  }
  return filename;
}

// 逐个查询目标名；已存在的文件、同名目录和本批先前写入的产物都不覆盖。
async function availableName(dir, leaf, start) {
  const base = stem(leaf);
  const ext = leaf.slice(base.length);
  for (let i = start; ; i++) {
    const candidate = i ? `${base} (${i})${ext}` : leaf;
    try {
      await dir.getFileHandle(candidate);
    } catch (e) {
      if (e.name === "NotFoundError") return { candidate, next: i + 1 };
      if (e.name !== "TypeMismatchError") throw e;
    }
  }
}

/** 顺序写入，避免大批量文件同时压盘。返回实际写入的相对路径。 */
export async function saveBlobsToDirectory(dirHandle, blobs, onWritten) {
  const written = [];
  const dirs = new Map();
  const nextSuffix = new Map();
  for (const { blob, filename, name } of blobs) {
    // 图片和视频使用 filename；GIF 拆帧和解包使用含子目录的 name。
    const path = filename ?? name;
    const parts = typeof path === "string" ? path.split("/") : [];
    if (!parts.length || parts.some((s) => !s || s === "." || s === ".." || s.includes("\\"))) {
      throw new AppError("保存失败", "文件路径无效");
    }
    const leaf = parts.pop();
    let dir = dirHandle;
    let prefix = "";
    for (const part of parts) {
      prefix += part + "/";
      if (!dirs.has(prefix)) dirs.set(prefix, await dir.getDirectoryHandle(part, { create: true }));
      dir = dirs.get(prefix);
    }
    const { candidate, next } = await availableName(dir, leaf, nextSuffix.get(path) ?? 0);
    await writeBlobToDirectory(dir, blob, candidate);
    nextSuffix.set(path, next);
    written.push(prefix + candidate);
    onWritten?.(written.length);
  }
  return written;
}

// 复用四个页面已缓存的下载模块；离线外壳在一次刷新后可能还没有新模块。
/** 四个页面共享同一套保存反馈；只撤掉上次保存的错误，不清除别的任务的提示。 */
export function bindFolderSave(button, err, { getItems, setStatus, stale }) {
  let lastError = "";
  button.addEventListener("click", async () => {
    if (button.disabled || stale()) return;
    const items = [...getItems()];
    if (!items.length) return;
    button.disabled = true;
    if (lastError && err.textContent === lastError) err.textContent = "";
    lastError = "";
    let saved = 0;
    setStatus("请选择保存文件夹");
    try {
      const dir = await pickOutputDirectory();
      if (stale()) return;
      setStatus(`正在保存 ${items.length} 个文件…`);
      const written = await saveBlobsToDirectory(dir, items, (count) => { saved = count; });
      if (!stale()) setStatus(`已保存 ${written.length} 个文件到所选文件夹`);
    } catch (e) {
      if (stale()) return;
      if (e instanceof AppError && e.detail === "已取消选择") {
        setStatus("已取消选择，未保存文件");
      } else {
        setStatus(`保存未完成，成功 ${saved}/${items.length} 个文件`);
        lastError = e?.name === "QuotaExceededError"
          ? "保存空间不足，请检查输出目录中的空文件，释放空间或更换文件夹后重试。"
          : friendlyError(e);
        err.textContent = lastError;
      }
    } finally {
      button.disabled = false;
    }
  });
}

// 同一输入的同一产物重做时应替换；不同输入即使同名也要分别保留。
// 用文件列表条目而非 File 作键，同一个 File 重复添加也有独立的条目。
export function createImageOutputs() {
  const items = [];
  const slots = new Map();
  const nextSuffix = new Map();
  const key = (name) => name.normalize("NFC").toLowerCase();

  function allocate(name) {
    const baseKey = key(name);
    let n = nextSuffix.get(baseKey);
    if (!n) {
      nextSuffix.set(baseKey, 1);
      return name;
    }
    const dot = name.lastIndexOf(".");
    const split = dot > 0 ? dot : name.length;
    let candidate;
    do {
      candidate = `${name.slice(0, split)} (${n++})${name.slice(split)}`;
    } while (nextSuffix.has(key(candidate)));
    nextSuffix.set(key(candidate), 1);
    nextSuffix.set(baseKey, n);
    return candidate;
  }

  function put(entry, { blob, filename }) {
    if (!slots.has(entry)) slots.set(entry, new Map());
    const byName = slots.get(entry);
    // 以原始输出名区分转换格式、裁剪及水印，不以分配后的下载名索引。
    let index = byName.get(filename);
    if (index === undefined) {
      index = items.length;
      byName.set(filename, index);
      items.push({ blob, filename: allocate(filename) });
    } else {
      // 文件夹选择器可能已取得了旧对象的快照。
      items[index] = { blob, filename: items[index].filename };
    }
    return items[index];
  }

  return { items, put };
}

/** 让元素可拖拽保存：把 Blob 包成 File 放进 DataTransfer，用户可拖到桌面/资源管理器。 */
export function enableDragSave(element, blob, filename) {
  if (!element || typeof element.setAttribute !== "function") return false;
  element.setAttribute("draggable", "true");
  element.addEventListener("dragstart", (ev) => {
    const dt = ev.dataTransfer;
    if (!dt || typeof dt.items !== "object" || !dt.items.add) return;
    dt.items.add(new File([blob], filename, { type: blob.type || "application/octet-stream" }));
    dt.effectAllowed = "copy";
  });
  return true;
}

export function baseName(pathLike) {
  const s = String(pathLike).replace(/\\/g, "/");
  const i = s.lastIndexOf("/");
  return i >= 0 ? s.slice(i + 1) : s;
}

export function stem(name) {
  const b = baseName(name);
  const i = b.lastIndexOf(".");
  return i > 0 ? b.slice(0, i) : b;
}
