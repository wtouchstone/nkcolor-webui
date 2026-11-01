(function (root) {
  'use strict';

  const ELEMENT_IDS = Object.freeze([
    'exportFolder',
    'exportFormat',
    'exportBitDepth',
    'exportNameTemplate',
    'uploadDestination',
    'immichSettings',
    'immichServerUrl',
    'immichApiKey',
    'immichUploadRaw',
    'immichCreateAlbum',
    'immichAlbumName',
    'exportButton',
    'exportStatus',
    'exportSelectionSummary',
    'exportResults',
  ]);

  function requiredFunction(value, name) {
    if (typeof value !== 'function') throw new TypeError(`export feature needs ${name}`);
    return value;
  }

  function clone(value) {
    if (Array.isArray(value)) return value.map(clone);
    if (value && typeof value === 'object') {
      return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, clone(item)]));
    }
    return value;
  }

  function selectedItems(selection) {
    if (!selection || typeof selection !== 'object' || Array.isArray(selection)) {
      throw new TypeError('export selection must contain selected and active images');
    }
    const selected = selection.selected === undefined ? [] : selection.selected;
    if (!Array.isArray(selected)) throw new TypeError('export selected images must be an array');
    return selected.length ? selected.slice() : selection.active ? [selection.active] : [];
  }

  function countText(count) {
    return count
      ? `${count} image${count === 1 ? '' : 's'} will export at full resolution.`
      : 'Open or check an image to export it.';
  }

  class ExportFeature {
    constructor(options) {
      if (!options || typeof options !== 'object') {
        throw new TypeError('export feature options must be an object');
      }
      this._lookup = requiredFunction(options.lookup, 'an element lookup function');
      this._getSelection = requiredFunction(options.getSelection, 'a selection function');
      this._targetState = null;
      if (options.targetState !== undefined) {
        const targetState = options.targetState || {};
        this._targetState = Object.freeze({
          saveCurrent: requiredFunction(targetState.saveCurrent, 'targetState.saveCurrent'),
          readEdit: requiredFunction(targetState.readEdit, 'targetState.readEdit'),
          completeEdit: requiredFunction(targetState.completeEdit, 'targetState.completeEdit'),
          readPrecalibration: requiredFunction(
            targetState.readPrecalibration,
            'targetState.readPrecalibration',
          ),
        });
        this._prepareTargets = null;
      } else {
        this._prepareTargets = requiredFunction(
          options.prepareTargets,
          'a target preparation function',
        );
      }
      this._serializeRequest = requiredFunction(options.serializeRequest, 'a request serializer');
      this._request = requiredFunction(options.request, 'a request function');
      this._document = options.document || root.document;
      if (!this._document || typeof this._document.createElement !== 'function') {
        throw new TypeError('export feature needs a document');
      }
      this._elements = {};
      for (const id of ELEMENT_IDS) {
        const element = this._lookup(id);
        if (!element) throw new Error(`export feature cannot find ${id}`);
        this._elements[id] = element;
      }
      this._bound = false;
      this._active = false;
      this._destinationChanged = () => this.syncDestination();
      this._albumChanged = () => this.syncDestination();
      this._exportClicked = () => this.export();
    }

    get bound() {
      return this._bound;
    }

    get active() {
      return this._active;
    }

    bind() {
      if (this._bound) return;
      this._bound = true;
      this._elements.uploadDestination.addEventListener('change', this._destinationChanged);
      this._elements.immichCreateAlbum.addEventListener('change', this._albumChanged);
      this._elements.exportButton.addEventListener('click', this._exportClicked);
      this.syncDestination();
      this.refreshSelection();
    }

    destroy() {
      if (!this._bound) return;
      this._bound = false;
      this._elements.uploadDestination.removeEventListener('change', this._destinationChanged);
      this._elements.immichCreateAlbum.removeEventListener('change', this._albumChanged);
      this._elements.exportButton.removeEventListener('click', this._exportClicked);
    }

    refreshSelection() {
      const items = selectedItems(this._getSelection());
      this._elements.exportSelectionSummary.textContent = countText(items.length);
      return items.length;
    }

    syncDestination() {
      const enabled = this._elements.uploadDestination.value === 'immich';
      this._elements.immichSettings.classList.toggle('hidden', !enabled);
      this._elements.immichAlbumName.disabled = !enabled || !this._elements.immichCreateAlbum.checked;
      this._elements.exportButton.textContent = enabled ? 'Export and upload' : 'Export';
    }

    setFormats(formats) {
      const available = formats && typeof formats === 'object' ? formats : {};
      const jxl = this._elements.exportFormat.querySelector('option[value="jxl"]');
      if (!jxl) return;
      jxl.disabled = !available.jxl;
      jxl.title = available.jxl ? 'Lossless JPEG XL' : 'JPEG XL is not available in this build.';
      if (!available.jxl && this._elements.exportFormat.value === 'jxl') {
        this._elements.exportFormat.value = 'tiff';
      }
    }

    prepareTargets(items) {
      if (!Array.isArray(items)) throw new TypeError('export targets must be an array');
      if (!this._targetState) return this._prepareTargets(items);
      this._targetState.saveCurrent();
      const precalibration = this._targetState.readPrecalibration() || {};
      return items.map(item => {
        const saved = clone(this._targetState.readEdit(item));
        const edit = clone(this._targetState.completeEdit(saved));
        edit.curves = clone(precalibration.curves);
        edit.matrix = clone(precalibration.matrix);
        if (precalibration.light !== undefined) edit.light = precalibration.light;
        edit.density_bounds = clone(
          precalibration.densityBounds === undefined
            ? precalibration.density_bounds
            : precalibration.densityBounds,
        );
        return {id: item.id, edit};
      });
    }

    async export() {
      if (this._active) return;
      const selection = selectedItems(this._getSelection());
      if (!selection.length) {
        this._elements.exportStatus.textContent = 'Open or check an image first.';
        return;
      }
      const items = this.prepareTargets(selection);
      const uploading = this._elements.uploadDestination.value === 'immich';
      this._active = true;
      this._elements.exportButton.disabled = true;
      this._elements.exportStatus.textContent = `Exporting ${items.length} image${items.length === 1 ? '' : 's'} at full resolution…`;
      this._elements.exportResults.replaceChildren();
      try {
        const payload = this._serializeRequest({
          folder: this._elements.exportFolder.value.trim(),
          format: this._elements.exportFormat.value,
          bit_depth: Number(this._elements.exportBitDepth.value),
          name_template: this._elements.exportNameTemplate.value,
          upload: {
            destination: this._elements.uploadDestination.value,
            server_url: this._elements.immichServerUrl.value.trim(),
            api_key: this._elements.immichApiKey.value,
            raw_scans: this._elements.immichUploadRaw.checked,
            create_album: this._elements.immichCreateAlbum.checked,
            album_name: this._elements.immichAlbumName.value.trim(),
          },
          items,
        });
        const result = await this._request('/api/export', payload);
        this._showResult(result, uploading);
      } catch (error) {
        this._elements.exportStatus.textContent = error instanceof Error ? error.message : String(error);
      } finally {
        this._active = false;
        this._elements.exportButton.disabled = false;
      }
    }

    _showResult(result, uploading) {
      this._elements.exportFolder.value = result.folder;
      const files = result.files || [];
      const uploads = result.uploads || [];
      this._elements.exportStatus.textContent = `Exported ${files.length} image${files.length === 1 ? '' : 's'}${uploading ? ` and uploaded ${uploads.length} file${uploads.length === 1 ? '' : 's'} to Immich` : ''}.`;
      for (const file of files) {
        const row = this._document.createElement('div');
        row.className = 'export-result';
        const path = this._document.createElement('span');
        path.textContent = file.path;
        path.title = file.path;
        const details = this._document.createElement('span');
        details.textContent = `${file.width}×${file.height} · ${file.bit_depth}-bit`;
        row.append(path, details);
        this._elements.exportResults.append(row);
      }
      for (const upload of uploads) {
        const row = this._document.createElement('div');
        row.className = 'export-result';
        const name = this._document.createElement('span');
        name.textContent = upload.name;
        const details = this._document.createElement('span');
        details.textContent = `Immich · ${upload.kind}`;
        row.append(name, details);
        this._elements.exportResults.append(row);
      }
      if (result.album) {
        const row = this._document.createElement('div');
        row.className = 'export-result';
        const name = this._document.createElement('span');
        name.textContent = this._elements.immichAlbumName.value.trim();
        const details = this._document.createElement('span');
        details.textContent = 'Immich album';
        row.append(name, details);
        this._elements.exportResults.append(row);
      }
    }
  }

  root.NkcolorExportFeature = Object.freeze({ExportFeature});
})(globalThis);
