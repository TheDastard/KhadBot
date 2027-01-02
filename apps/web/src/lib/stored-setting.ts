// apps/web/src/lib/stored-setting.ts
//
// One setting remembered per browser in localStorage: the store behind the rail, the replay's layout, layers and lens,
// and the timeline's channels. The owner gives the key and the saved format; `parse` takes anything (null when nothing
// is saved) and must give the same value for null every time, which is the default and what the server renders. A
// storage that refuses (a private window) is not asked again: this page keeps the setting until it closes. A change in
// another tab arrives through the "storage" event, listened to only while something reads the setting.

"use client";

import { useSyncExternalStore } from "react";

export interface StoredSetting<T> {
  /** The setting now, outside React: the same object until what is saved changes. */
  read: () => T;
  write: (value: T) => void;
  /** The setting, rendering again when it changes; the default on the server and during hydration. */
  useValue: () => T;
  /** Forget the in-memory fallback and cache (tests only). */
  reset: () => void;
}

export function storedSetting<T>(
  key: string,
  parse: (raw: string | null) => T,
  serialize: (value: T) => string,
): StoredSetting<T> {
  const listeners = new Set<() => void>();
  let memory: string | null = null;
  let refused = false;
  // The last string read and its parsed value, so useSyncExternalStore gets a stable one.
  let cache: { raw: string | null; value: T } | undefined;

  function readRaw(): string | null {
    if (!refused) {
      try {
        return window.localStorage.getItem(key);
      } catch {
        refused = true;
      }
    }
    return memory;
  }

  function read(): T {
    const raw = readRaw();
    if (!cache || raw !== cache.raw) cache = { raw, value: parse(raw) };
    return cache.value;
  }

  const notify = () => listeners.forEach((listener) => listener());

  function write(value: T) {
    const raw = serialize(value);
    memory = raw;
    if (!refused) {
      try {
        window.localStorage.setItem(key, raw);
      } catch {
        refused = true;
      }
    }
    notify();
  }

  function onStorage(event: StorageEvent) {
    if (event.key === key || event.key === null) notify();
  }

  function subscribe(listener: () => void): () => void {
    listeners.add(listener);
    if (listeners.size === 1) window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(listener);
      if (listeners.size === 0) window.removeEventListener("storage", onStorage);
    };
  }

  const serverValue = () => parse(null);

  function useValue(): T {
    return useSyncExternalStore(subscribe, read, serverValue);
  }

  function reset() {
    memory = null;
    refused = false;
    cache = undefined;
  }

  return { read, write, useValue, reset };
}
