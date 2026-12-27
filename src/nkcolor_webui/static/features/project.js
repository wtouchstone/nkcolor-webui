(function (root) {
  'use strict';

  const MODES = Object.freeze(['project', 'scan', 'export']);
  const SORT_KEYS = Object.freeze(['name', 'created_at']);

  function folderCreatedTimestamp(folder) {
    const raw = folder?.created_at;
    if (raw === null || raw === undefined || raw === '') return null;
    const value = Number(raw);
    return Number.isFinite(value) ? value : null;
  }

  function formatCreatedDate(value) {
    if (value === null) return '';
    const date = new Date(value * 1000);
    if (!Number.isFinite(date.getTime())) return '';
    return new Intl.DateTimeFormat(undefined, {
      year: 'numeric',
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    }).format(date);
  }

  function compareFolderNames(a, b) {
    return String(a?.name || '').localeCompare(String(b?.name || ''), undefined, {
      numeric: true,
      sensitivity: 'base',
    });
  }

  function sortFolders(folders, key, direction) {
    const factor = direction === 'desc' ? -1 : 1;
    return folders.slice().sort((a, b) => {
      if (key === 'created_at') {
        const aTime = folderCreatedTimestamp(a);
        const bTime = folderCreatedTimestamp(b);
        if (aTime === null && bTime === null) return compareFolderNames(a, b);
        if (aTime === null) return 1;
        if (bTime === null) return -1;
        if (aTime !== bTime) return (aTime - bTime) * factor;
        return compareFolderNames(a, b);
      }
      return compareFolderNames(a, b) * factor;
    });
  }

  function identity(value) {
    return value;
  }

  function noAction() {}

  /** Describe scanner work that an Open Folder must not silently disturb. */
  function scannerHoldMessage(hold, selectedPath) {
    const folders = Array.from(new Set(
      (Array.isArray(hold.folders) ? hold.folders : []).map(String).filter(Boolean),
    ));
    const frames = Math.max(0, Math.trunc(Number(hold.frames) || 0));
    const lines = ['The scanner is still working.'];
    if (frames === 1) lines.push('1 frame is scanning or waiting in the scanner queue.');
    else if (frames > 1) {
      lines.push(`${frames} frames are scanning or waiting in the scanner queue.`);
    }
    if (folders.length === 1) {
      lines.push(`That work saves into:\n  ${folders[0]}`);
      lines.push('It keeps that folder. Opening another folder does not move it '
        + 'and does not stop it.');
    } else if (folders.length > 1) {
      lines.push(`That work saves into:\n  ${folders.join('\n  ')}`);
      lines.push('Each one keeps its own folder. Opening another folder does not '
        + 'move them and does not stop them.');
    } else {
      lines.push('Opening another folder does not stop it.');
    }
    lines.push(`Open ${selectedPath} now?`);
    return lines.join('\n\n');
  }

  /** Split a path into its parts, and say whether it is a Windows-style path. */
  function pathParts(path) {
    const text = String(path || '').trim();
    const windows = /^[A-Za-z]:/.test(text) || text.startsWith('\\\\') || text.includes('\\');
    const slashed = text.replace(/\\/g, '/');
    const root = /^\/\/[^/]/.test(slashed) ? '//' : (slashed.startsWith('/') ? '/' : '');
    const parts = slashed.split('/').filter(Boolean);
    return {windows, root, parts};
  }

  /**
   * Choose the Export folder after the open project folder changes.
   *
   * A field that is empty gets `<new project>/exports`. A field that holds the
   * previous project folder, or a folder inside it, moves to the same place
   * under the new project folder. Any other value belongs to the user and is
   * returned unchanged. Both separator styles match, trailing separators are
   * ignored, and a Windows-style path compares without regard to case. A
   * sibling such as `<previous>2` is not inside `<previous>`.
   */
  function exportFolderAfterProjectChange(current, previousProject, nextProject) {
    const field = String(current || '');
    const next = pathParts(nextProject);
    if (!next.parts.length && !next.root) return field;
    const separator = next.windows && !String(nextProject).includes('/') ? '\\' : '/';
    const under = (...tail) => next.root.replace(/\//g, separator)
      + [...next.parts, ...tail].join(separator);
    if (!field.trim()) return under('exports');
    const previous = pathParts(previousProject);
    const old = pathParts(field);
    if (!previous.parts.length && !previous.root) return field;
    if (old.root !== previous.root || old.parts.length < previous.parts.length) return field;
    const fold = previous.windows || old.windows;
    const same = (a, b) => (fold ? a.toLowerCase() === b.toLowerCase() : a === b);
    for (let index = 0; index < previous.parts.length; index += 1) {
      if (!same(old.parts[index], previous.parts[index])) return field;
    }
    return under(...old.parts.slice(previous.parts.length));
  }

  class ProjectFeature {
    constructor(options = {}) {
      const elements = options.elements || {};
      const required = [
        'fileMenuButton',
        'fileMenu',
        'openFolderButton',
        'scanFolderBrowse',
        'exportFolderBrowse',
        'dialog',
        'title',
        'path',
        'up',
        'go',
        'places',
        'breadcrumbs',
        'list',
        'newFolderName',
        'createFolder',
        'chooseFolder',
        'scanFolder',
        'exportFolder',
      ];
      for (const name of required) {
        if (!elements[name]) throw new TypeError(`ProjectFeature needs the ${name} element.`);
      }
      if (typeof options.request !== 'function') {
        throw new TypeError('ProjectFeature needs a request function.');
      }
      if (typeof options.readStartPath !== 'function') {
        throw new TypeError('ProjectFeature needs a readStartPath function.');
      }
      const serializers = options.serializers || {};
      for (const name of ['openFolder', 'createFolder']) {
        if (serializers[name] !== undefined && typeof serializers[name] !== 'function') {
          throw new TypeError(`ProjectFeature serializer ${name} must be a function.`);
        }
      }
      if (options.notify !== undefined && typeof options.notify !== 'function') {
        throw new TypeError('ProjectFeature notify must be a function.');
      }
      this._elements = elements;
      this._request = options.request;
      this._serializers = {
        openFolder: serializers.openFolder || identity,
        createFolder: serializers.createFolder || identity,
      };
      this._readStartPath = options.readStartPath;
      this._notifyCallback = options.notify || noAction;
      this._scannerHold = typeof options.scannerHold === 'function'
        ? options.scannerHold
        : () => null;
      this._confirmScannerHold = typeof options.confirmScannerHold === 'function'
        ? options.confirmScannerHold
        : (message => root.confirm(message));
      this._mode = 'project';
      this._browserPath = '';
      this._projectPath = '';
      this._library = [];
      // Folders made with New folder in this session, by path, with their names.
      this._createdFolders = new Map();
      this._listeners = [];
      this._bound = false;
      this._disposed = false;
      // Each browse gets a number. Only the newest answer may change the
      // dialog, so a slow answer about an earlier click cannot win.
      this._browseSequence = 0;
      this._browsePending = null;
      this._sortKey = 'name';
      this._sortDirection = 'asc';
      this._currentFolders = [];
    }

    get browserPath() {
      return this._browserPath;
    }

    get projectPath() {
      return this._projectPath;
    }

    get library() {
      return this._library.slice();
    }

    _notify(type, detail) {
      return this._notifyCallback(type, detail, this);
    }

    _closeFileMenu() {
      this._elements.fileMenu.classList.add('hidden');
      this._elements.fileMenuButton.setAttribute('aria-expanded', 'false');
    }

    _listen(element, type, listener) {
      element.addEventListener(type, listener);
      this._listeners.push([element, type, listener]);
    }

    _safe(action, scope) {
      Promise.resolve()
        .then(action)
        .catch(error => this._reportError(error, {mode: this._mode, path: this._browserPath, scope}));
    }

    _folderField(mode) {
      if (mode === 'scan') return this._elements.scanFolder;
      if (mode === 'export') return this._elements.exportFolder;
      return null;
    }

    _setViewerProcessing(show, message = 'Processing image…') {
      const element = this._elements.viewerProcessing;
      if (!element) return;
      element.title = message;
      element.setAttribute('aria-label', message);
      element.classList.toggle('hidden', !show);
    }

    _reportError(error, detail = {}) {
      const message = error instanceof Error ? error.message : String(error);
      if (this._elements.connection) this._elements.connection.textContent = message;
      this._notify('error', {...detail, error, message});
      return null;
    }

    _projectOpenFailed(error, mode, path) {
      if (this._elements.projectName) this._elements.projectName.textContent = 'Folder open failed';
      if (this._elements.emptyPreview) this._elements.emptyPreview.textContent = 'Could not open folder.';
      this._setViewerProcessing(false);
      return this._reportError(error, {mode, path});
    }

    setProject(path, library) {
      const previousPath = this._projectPath;
      this._projectPath = String(path || '');
      // Every change of the open folder passes through here, whether the user
      // opened it or the server reported it. The Export folder follows it.
      if (this._projectPath && this._projectPath !== previousPath) {
        this._elements.exportFolder.value = exportFolderAfterProjectChange(
          this._elements.exportFolder.value, previousPath, this._projectPath,
        );
      }
      this._library = Array.isArray(library) ? library.slice() : [];
      if (!this._elements.dialog.open) this._browserPath = this._projectPath;
      if (this._elements.projectName) {
        this._elements.projectName.textContent = this._projectPath || 'No folder open';
      }
      return {path: this._projectPath, library: this.library};
    }

    _folderButton(parent, item, className = '') {
      const button = parent.ownerDocument.createElement('button');
      button.type = 'button';
      button.textContent = item.name;
      button.title = item.path;
      button.dataset.folderPath = item.path;
      if (className) button.className = className;
      return button;
    }

    _folderRow(parent, item) {
      const doc = parent.ownerDocument;
      const button = doc.createElement('button');
      button.type = 'button';
      button.className = 'folder-entry';
      button.title = item.path;
      button.dataset.folderPath = item.path;

      const nameCell = doc.createElement('span');
      nameCell.className = 'folder-entry-name';
      const label = doc.createElement('span');
      label.className = 'folder-entry-label';
      label.textContent = item.name;
      nameCell.append(label);

      const dateCell = doc.createElement('span');
      dateCell.className = 'folder-entry-date';
      const timestamp = folderCreatedTimestamp(item);
      dateCell.textContent = formatCreatedDate(timestamp);

      button.append(nameCell, dateCell);
      return button;
    }

    _folderListHeader(parent) {
      const doc = parent.ownerDocument;
      const header = doc.createElement('div');
      header.className = 'folder-list-header';
      header.setAttribute('role', 'row');
      const columns = [
        ['name', 'Name'],
        ['created_at', 'Date created'],
      ];
      for (const [key, label] of columns) {
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = 'folder-sort-button';
        button.dataset.sortKey = key;
        const active = this._sortKey === key;
        if (active) {
          button.dataset.sortDirection = this._sortDirection;
          button.setAttribute(
            'aria-sort',
            this._sortDirection === 'asc' ? 'ascending' : 'descending',
          );
        } else {
          button.setAttribute('aria-sort', 'none');
        }
        const text = doc.createElement('span');
        text.textContent = label;
        const glyph = doc.createElement('span');
        glyph.className = 'folder-sort-glyph';
        glyph.setAttribute('aria-hidden', 'true');
        button.append(text, glyph);
        header.append(button);
      }
      return header;
    }

    _renderFolderList() {
      const list = this._elements.list;
      list.replaceChildren();
      if (!this._currentFolders.length) {
        const empty = list.ownerDocument.createElement('span');
        empty.className = 'folder-empty';
        empty.textContent = 'No folders here';
        list.append(empty);
        return;
      }
      list.append(this._folderListHeader(list));
      const sorted = sortFolders(this._currentFolders, this._sortKey, this._sortDirection);
      for (const folder of sorted) {
        list.append(this._folderRow(list, folder));
      }
    }

    _toggleSort(key) {
      if (!SORT_KEYS.includes(key)) return;
      if (this._sortKey === key) {
        this._sortDirection = this._sortDirection === 'asc' ? 'desc' : 'asc';
      } else {
        this._sortKey = key;
        this._sortDirection = key === 'created_at' ? 'desc' : 'asc';
      }
      this._renderFolderList();
    }

    async browse(path = '') {
      if (this._disposed) return null;
      const sequence = ++this._browseSequence;
      const pending = this._browseNow(path, sequence);
      this._browsePending = pending;
      try {
        return await pending;
      } finally {
        if (this._browsePending === pending) this._browsePending = null;
      }
    }

    /** Wait until the newest browse has answered or failed. */
    async _settleBrowse() {
      while (this._browsePending) {
        const pending = this._browsePending;
        try {
          await pending;
        } catch (error) {
          // The browse that failed reports its own error.
        }
        if (this._browsePending === pending) break;
      }
    }

    async _browseNow(path, sequence) {
      let data;
      try {
        data = await this._request(`/api/folders?path=${encodeURIComponent(path)}`);
      } catch (error) {
        // Keep the dialog open and say why the list is empty. Closing it
        // made a failed request look like a one-frame flash.
        if (sequence === this._browseSequence && !this._disposed) this._showBrowseError(error);
        throw error;
      }
      if (sequence !== this._browseSequence || this._disposed) return null;
      this._browserPath = String(data.path || '');
      const elements = this._elements;
      elements.path.value = this._browserPath;
      elements.up.disabled = !data.parent;
      elements.up.dataset.path = data.parent || '';
      elements.createFolder.disabled = !data.writable;

      elements.places.replaceChildren();
      for (const place of data.places || []) {
        const button = this._folderButton(elements.places, place);
        button.classList.toggle('active', place.path === data.path);
        elements.places.append(button);
      }

      elements.breadcrumbs.replaceChildren();
      for (const crumb of data.breadcrumbs || []) {
        elements.breadcrumbs.append(this._folderButton(elements.breadcrumbs, crumb));
      }
      // Show the end of a long path: the open folder is the useful part
      elements.breadcrumbs.scrollLeft = elements.breadcrumbs.scrollWidth;
      elements.path.scrollLeft = elements.path.scrollWidth;

      this._currentFolders = Array.isArray(data.folders) ? data.folders.slice() : [];
      this._renderFolderList();
      return data;
    }

    _showBrowseError(error) {
      const list = this._elements.list;
      const message = error instanceof Error ? error.message : String(error);
      const item = list.ownerDocument.createElement('span');
      item.className = 'folder-empty folder-error';
      item.setAttribute('role', 'alert');
      item.textContent = `Could not list folders. ${message}`;
      list.replaceChildren(item);
    }

    async open(mode) {
      if (!MODES.includes(mode)) throw new RangeError('Project mode must be project, scan, or export.');
      if (this._disposed) throw new Error('Cannot open a disposed ProjectFeature.');
      this._mode = mode;
      this._elements.title.textContent = mode === 'project'
        ? 'Open folder'
        : mode === 'export' ? 'Choose export folder' : 'Choose scan folder';
      const field = this._folderField(mode);
      const supplied = this._readStartPath(mode, {
        projectPath: this._projectPath,
        browserPath: this._browserPath,
      });
      const start = field?.value || supplied || this._projectPath || this._browserPath || '';
      this._elements.dialog.showModal();
      try {
        return await this.browse(start);
      } catch (error) {
        // The dialog stays open with the failure in its list.
        return this._reportError(error, {mode, path: start, scope: 'browse'});
      }
    }

    async _createFolder() {
      const name = this._elements.newFolderName.value.trim();
      if (!name) return null;
      const payload = this._serializers.createFolder({parent: this._browserPath, name});
      const created = await this._request('/api/folders/create', payload);
      this._createdFolders.set(created.path, name);
      this._elements.newFolderName.value = '';
      return this.browse(created.path);
    }

    async _chooseFolder() {
      const mode = this._mode;
      // Choose opens the folder the user picked. A click may still be
      // waiting for its answer, and a typed path may not have been browsed.
      await this._settleBrowse();
      const typed = this._elements.path.value.trim();
      if (typed && typed !== this._browserPath) {
        const data = await this.browse(typed);
        if (!data) return null;
      }
      const selectedPath = this._browserPath;
      // Opening a folder also becomes the scan folder. Say plainly what
      // happens to work the scanner has already started or queued.
      if (mode !== 'export') {
        const hold = this._scannerHold();
        if (hold && !this._confirmScannerHold(scannerHoldMessage(hold, selectedPath))) {
          this._notify('open-declined', {mode, path: selectedPath, hold});
          return null;
        }
      }
      this._elements.dialog.close();
      if (mode === 'export') {
        this._elements.exportFolder.value = selectedPath;
        const detail = {mode, path: selectedPath, selectedPath, library: null};
        this._notify('opened', detail);
        return detail;
      }

      if (mode === 'scan') {
        this._elements.scanFolder.value = selectedPath;
      }
      this._library = [];
      if (this._elements.projectName) {
        this._elements.projectName.textContent = `Opening ${selectedPath}…`;
      }
      if (this._elements.emptyPreview) this._elements.emptyPreview.textContent = 'Opening folder…';
      this._setViewerProcessing(true, 'Opening folder…');
      this._notify('opening', {mode, path: selectedPath, library: []});

      try {
        const payload = this._serializers.openFolder({path: selectedPath});
        const opened = await this._request('/api/project/open', payload);
        const path = opened.project_path || selectedPath;
        const library = Array.isArray(opened.library) ? opened.library : [];
        this.setProject(path, library);
        this._elements.scanFolder.value = mode === 'scan' ? selectedPath : path;
        if (this._elements.emptyPreview) {
          this._elements.emptyPreview.textContent = library.length
            ? 'Preparing scans…'
            : 'This folder has no TIFF scans.';
        }
        this._setViewerProcessing(library.length > 0, 'Preparing scans…');
        const generation = Number(opened.project_generation);
        const detail = {
          mode,
          path,
          selectedPath,
          library: this.library,
          generation: Number.isFinite(generation) ? generation : null,
          createdName: this._createdFolders.get(selectedPath) ?? null,
        };
        this._notify('opened', detail);
        return detail;
      } catch (error) {
        return this._projectOpenFailed(error, mode, selectedPath);
      }
    }

    _browseFromEvent(event) {
      const button = event.target.closest('button[data-folder-path]');
      if (!button || !event.currentTarget.contains(button)) return;
      this._safe(() => this.browse(button.dataset.folderPath), 'browse');
    }

    bind() {
      if (this._bound || this._disposed) return this;
      this._bound = true;
      const elements = this._elements;
      this._listen(elements.fileMenuButton, 'click', () => {
        const hidden = elements.fileMenu.classList.toggle('hidden');
        elements.fileMenuButton.setAttribute('aria-expanded', String(!hidden));
      });
      // The menu closes on a press anywhere outside it, and on Escape
      // (user report, 2026-12-04: "the file menu does not soft dismiss").
      const page = elements.fileMenuButton.ownerDocument;
      this._listen(page, 'pointerdown', event => {
        const target = event.target;
        if (elements.fileMenu.contains(target) || elements.fileMenuButton.contains(target)) return;
        this._closeFileMenu();
      });
      this._listen(page, 'keydown', event => {
        if (event.key !== 'Escape' || elements.fileMenu.classList.contains('hidden')) return;
        this._closeFileMenu();
        elements.fileMenuButton.focus();
      });
      this._listen(elements.openFolderButton, 'click', () => {
        this._closeFileMenu();
        this._safe(() => this.open('project'), 'browse');
      });
      this._listen(elements.scanFolderBrowse, 'click', () => {
        this._safe(() => this.open('scan'), 'browse');
      });
      this._listen(elements.exportFolderBrowse, 'click', () => {
        this._safe(() => this.open('export'), 'browse');
      });
      this._listen(elements.up, 'click', () => {
        this._safe(() => this.browse(elements.up.dataset.path || ''), 'browse');
      });
      this._listen(elements.go, 'click', () => {
        this._safe(() => this.browse(elements.path.value), 'browse');
      });
      this._listen(elements.path, 'keydown', event => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        this._safe(() => this.browse(elements.path.value), 'browse');
      });
      this._listen(elements.createFolder, 'click', () => {
        this._safe(() => this._createFolder(), 'create');
      });
      this._listen(elements.newFolderName, 'keydown', event => {
        if (event.key !== 'Enter') return;
        event.preventDefault();
        elements.createFolder.click();
      });
      this._listen(elements.chooseFolder, 'click', () => {
        this._safe(() => this._chooseFolder(), 'open');
      });
      for (const container of [elements.places, elements.breadcrumbs]) {
        this._listen(container, 'click', event => this._browseFromEvent(event));
      }
      this._listen(elements.list, 'click', event => {
        const sortButton = event.target.closest('button[data-sort-key]');
        if (sortButton && elements.list.contains(sortButton)) {
          this._toggleSort(sortButton.dataset.sortKey);
          return;
        }
        this._browseFromEvent(event);
      });
      return this;
    }

    dispose() {
      if (this._disposed) return;
      this._disposed = true;
      for (const [element, type, listener] of this._listeners) {
        element.removeEventListener(type, listener);
      }
      this._listeners = [];
      this._bound = false;
    }
  }

  root.NkcolorProjectFeature = Object.freeze({
    MODES, ProjectFeature, scannerHoldMessage, exportFolderAfterProjectChange,
  });
})(globalThis);
