(function (root) {
  'use strict';

  const identity = value => value;
  const noop = () => {};

  function requireFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`${name} must be a function`);
    return value;
  }

  function scrollTargets(value, container) {
    const resolved = typeof value === 'function' ? value() : value;
    const targets = resolved === undefined ? [container] : Array.isArray(resolved) ? resolved : [resolved];
    const unique = [];
    for (const target of targets) {
      if (!target || unique.includes(target)) continue;
      unique.push(target);
    }
    return unique;
  }

  function preserveScroll(targets) {
    return targets.map(target => ({
      target,
      top: Number(target.scrollTop) || 0,
      left: Number(target.scrollLeft) || 0,
    }));
  }

  function restoreScroll(saved) {
    for (const {target, top, left} of saved) {
      target.scrollTop = top;
      target.scrollLeft = left;
    }
  }

  class KeyedList {
    constructor(container, options = {}) {
      if (!container || typeof container.insertBefore !== 'function' || typeof container.removeChild !== 'function') {
        throw new TypeError('KeyedList container must support DOM child operations');
      }
      this.container = container;
      this.key = requireFunction(options.key || identity, 'KeyedList key');
      this.create = requireFunction(options.create, 'KeyedList create');
      this.update = options.update === undefined ? null : requireFunction(options.update, 'KeyedList update');
      this.dispose = options.dispose === undefined ? noop : requireFunction(options.dispose, 'KeyedList dispose');
      this.scrollContainers = options.scrollContainers;
      this.records = new Map();
    }

    get size() {
      return this.records.size;
    }

    has(key) {
      return this.records.has(key);
    }

    node(key) {
      return this.records.get(key)?.node;
    }

    keys() {
      return this.records.keys();
    }

    set(items) {
      if (items == null || typeof items[Symbol.iterator] !== 'function') {
        throw new TypeError('KeyedList items must be iterable');
      }
      const entries = Array.from(items, (item, index) => ({item, key: this.key(item, index), index}));
      const seen = new Set();
      for (const entry of entries) {
        if (entry.key === undefined || entry.key === null) throw new TypeError('KeyedList keys must not be null');
        if (seen.has(entry.key)) throw new Error(`Duplicate KeyedList key: ${String(entry.key)}`);
        seen.add(entry.key);
      }

      const savedScroll = preserveScroll(scrollTargets(this.scrollContainers, this.container));
      const next = new Map();
      try {
        for (const entry of entries) {
          const current = this.records.get(entry.key);
          let node;
          if (current) {
            node = current.node;
            if (this.update) {
              const result = this.update(node, entry.item, current.item, entry.index);
              if (result !== undefined && result !== null) node = result;
            }
          } else {
            node = this.create(entry.item, entry.key, entry.index);
          }
          if (!node) throw new TypeError(`KeyedList create/update returned no node for ${String(entry.key)}`);
          next.set(entry.key, {node, item: entry.item});
        }

        for (let index = 0; index < entries.length; index += 1) {
          const node = next.get(entries[index].key).node;
          const position = this.container.children[index] || null;
          if (position !== node) this.container.insertBefore(node, position);
        }

        for (const [key, record] of this.records) {
          const kept = next.get(key);
          if (kept?.node === record.node) continue;
          if (record.node.parentNode === this.container) this.container.removeChild(record.node);
          this.dispose(record.node, record.item, key);
        }
        this.records = next;
      } finally {
        restoreScroll(savedScroll);
      }
      return this;
    }

    clear() {
      return this.set([]);
    }
  }

  function cloneState(value, seen = new Map()) {
    if (value === null || typeof value !== 'object') return value;
    if (seen.has(value)) throw new TypeError('AppStore state must not contain cycles');
    if (Array.isArray(value)) {
      seen.set(value, true);
      const result = value.map(item => cloneState(item, seen));
      seen.delete(value);
      return result;
    }
    const prototype = Object.getPrototypeOf(value);
    if (prototype !== null && prototype?.constructor?.name !== 'Object') {
      throw new TypeError('AppStore state must contain only plain objects, arrays, and primitive values');
    }
    seen.set(value, true);
    const result = {};
    for (const [key, item] of Object.entries(value)) result[key] = cloneState(item, seen);
    seen.delete(value);
    return result;
  }

  function freezeState(value) {
    if (value === null || typeof value !== 'object' || Object.isFrozen(value)) return value;
    for (const item of Object.values(value)) freezeState(item);
    return Object.freeze(value);
  }

  function stateEqual(first, second) {
    if (Object.is(first, second)) return true;
    if (first === null || second === null || typeof first !== 'object' || typeof second !== 'object') return false;
    if (Array.isArray(first) !== Array.isArray(second)) return false;
    const firstKeys = Object.keys(first);
    const secondKeys = Object.keys(second);
    if (firstKeys.length !== secondKeys.length) return false;
    for (const key of firstKeys) {
      if (!Object.prototype.hasOwnProperty.call(second, key) || !stateEqual(first[key], second[key])) return false;
    }
    return true;
  }

  function sectionName(name) {
    if (typeof name !== 'string' || !name.trim()) throw new TypeError('AppStore section name must be a non-empty string');
    return name;
  }

  class AppStore {
    constructor(initialSections = {}) {
      if (!initialSections || typeof initialSections !== 'object' || Array.isArray(initialSections)) {
        throw new TypeError('AppStore initial sections must be an object');
      }
      this.sections = new Map();
      this.listeners = new Map();
      this.versions = new Map();
      for (const [rawName, initial] of Object.entries(initialSections)) {
        const name = sectionName(rawName);
        this.sections.set(name, freezeState(cloneState(initial)));
        this.listeners.set(name, new Set());
        this.versions.set(name, 0);
      }
    }

    names() {
      return this.sections.keys();
    }

    requireSection(name) {
      const valid = sectionName(name);
      if (!this.sections.has(valid)) throw new RangeError(`Unknown AppStore section: ${valid}`);
      return valid;
    }

    get(name) {
      return this.sections.get(this.requireSection(name));
    }

    version(name) {
      return this.versions.get(this.requireSection(name));
    }

    set(name, value) {
      const valid = this.requireSection(name);
      const previous = this.sections.get(valid);
      const next = freezeState(cloneState(value));
      if (stateEqual(previous, next)) return previous;
      this.sections.set(valid, next);
      const version = this.versions.get(valid) + 1;
      this.versions.set(valid, version);
      const errors = [];
      for (const listener of Array.from(this.listeners.get(valid))) {
        try {
          listener(next, previous, {section: valid, version});
        } catch (error) {
          errors.push(error);
        }
      }
      if (errors.length) throw errors[0];
      return next;
    }

    update(name, change) {
      const valid = this.requireSection(name);
      requireFunction(change, 'AppStore update');
      return this.set(valid, change(this.sections.get(valid)));
    }

    subscribe(name, listener, options = {}) {
      const valid = this.requireSection(name);
      requireFunction(listener, 'AppStore listener');
      const listeners = this.listeners.get(valid);
      listeners.add(listener);
      if (options.immediate) listener(this.sections.get(valid), undefined, {section: valid, version: this.versions.get(valid)});
      let active = true;
      return () => {
        if (!active) return;
        active = false;
        listeners.delete(listener);
      };
    }

    snapshot() {
      const result = {};
      for (const [name, value] of this.sections) result[name] = value;
      return Object.freeze(result);
    }
  }

  root.NkcolorBrowserState = Object.freeze({KeyedList, AppStore});
})(typeof globalThis === 'undefined' ? this : globalThis);
