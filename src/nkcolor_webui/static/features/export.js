(function (root) {
  'use strict';

  const ELEMENT_IDS = Object.freeze([
    'exportFolder',
    'exportFormat',
    'exportBitDepth',
    'exportColor',
    'exportEncoding',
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

  // Labels and help for the encoder settings. The formats, ranges, and defaults
  // come from NkcolorApiModels.EXPORT_FORMATS.
  const SETTING_LABELS = Object.freeze({
    compression: 'Compression',
    level: 'Compression',
    lossless: 'Lossless',
    distance: 'Distance',
    effort: 'Effort',
    quality: 'Quality',
    chroma: 'Color detail',
  });
  const CHOICE_LABELS = Object.freeze({
    deflate: 'Deflate',
    lzw: 'LZW',
    zstd: 'Zstandard',
    none: 'None',
    444: 'Full (4:4:4)',
    422: 'Half (4:2:2)',
    420: 'Quarter (4:2:0)',
  });
  const CHOICE_HOVER = Object.freeze({
    zstd: 'Many apps, Photoshop included, cannot open this kind of TIFF.',
  });
  const RANGE_STEPS = Object.freeze({distance: 0.1});
  const LOSSY_SETTINGS = new Set(['distance', 'quality', 'chroma']);
  const LOSSLESS_REASON = 'Lossless files do not use this setting.';
  const EFFORT_HELP = 'Higher effort makes smaller files, but takes longer.';
  const FORMAT_HELP = Object.freeze({
    png: 'Higher compression makes smaller files, but takes longer. The pixels stay the same.',
    jxl: `Lower distance keeps more detail. ${EFFORT_HELP}`,
    webp: EFFORT_HELP,
    avif: EFFORT_HELP,
  });

  function encodingDefaults(formats) {
    return Object.fromEntries(Object.entries(formats).map(([format, spec]) => [
      format,
      Object.fromEntries(Object.entries(spec.settings).map(([name, setting]) => [name, setting[2]])),
    ]));
  }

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
        });
        this._prepareTargets = null;
      } else {
        this._prepareTargets = requiredFunction(
          options.prepareTargets,
          'a target preparation function',
        );
      }
      // Export sends image ids only. The server holds each image's edit and
      // the roll's pre-calibration, so this must finish saving them first.
      this._flushState = options.flushState === undefined
        ? null
        : requiredFunction(options.flushState, 'a state flush function');
      this._RangeControl = requiredFunction(
        options.components?.RangeControl,
        'components.RangeControl',
      );
      if (!options.formats || typeof options.formats !== 'object') {
        throw new TypeError('export feature needs the export formats');
      }
      this._formats = options.formats;
      this._encoding = encodingDefaults(this._formats);
      this._bitDepths = {};
      this._encodingControls = [];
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
      this._elements.exportCancelButton = this._lookup('exportCancelButton') || null;
      this._bound = false;
      this._active = false;
      this._cancelRequested = false;
      this._destinationChanged = () => this.syncDestination();
      this._albumChanged = () => this.syncDestination();
      this._exportClicked = () => this.export();
      this._cancelClicked = () => this.cancel();
      this._formatChanged = () => this.syncFormat();
      this._bitDepthChanged = () => {
        this._bitDepths[this._elements.exportFormat.value] = Number(this._elements.exportBitDepth.value);
      };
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
      if (this._elements.exportCancelButton) {
        this._elements.exportCancelButton.addEventListener('click', this._cancelClicked);
      }
      this._elements.exportFormat.addEventListener('change', this._formatChanged);
      this._elements.exportBitDepth.addEventListener('change', this._bitDepthChanged);
      this.syncDestination();
      this.syncFormat();
      this.refreshSelection();
    }

    destroy() {
      if (!this._bound) return;
      this._bound = false;
      this._elements.uploadDestination.removeEventListener('change', this._destinationChanged);
      this._elements.immichCreateAlbum.removeEventListener('change', this._albumChanged);
      this._elements.exportButton.removeEventListener('click', this._exportClicked);
      if (this._elements.exportCancelButton) {
        this._elements.exportCancelButton.removeEventListener('click', this._cancelClicked);
      }
      this._elements.exportFormat.removeEventListener('change', this._formatChanged);
      this._elements.exportBitDepth.removeEventListener('change', this._bitDepthChanged);
      this._clearEncodingControls();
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
      for (const option of this._elements.exportFormat.querySelectorAll('option')) {
        // TIFF and PNG need no optional codec.
        const usable = ['tiff', 'png'].includes(option.value) || Boolean(available[option.value]);
        option.disabled = !usable;
        if (usable) option.removeAttribute('title');
        else option.title = `${this._formats[option.value]?.label || option.value} is not available in this build.`;
      }
      if (this._elements.exportFormat.selectedOptions[0]?.disabled) {
        this._elements.exportFormat.value = 'tiff';
        this.syncFormat();
      }
    }

    /** The encoder settings the next export sends for one format. */
    encodingFor(format) {
      return clone(this._encoding[format] || {});
    }

    /** Show the bit depths and encoder settings of the selected format. */
    syncFormat() {
      const format = this._elements.exportFormat.value;
      const spec = this._formats[format];
      if (!spec) return;
      const depth = this._elements.exportBitDepth;
      // Each format keeps its own bit depth, as it keeps its other settings.
      const kept = this._bitDepths[format];
      depth.replaceChildren(...spec.bitDepths.map(bits => {
        const option = this._document.createElement('option');
        option.value = String(bits);
        option.textContent = `${bits}-bit`;
        return option;
      }));
      depth.value = String(spec.bitDepths.includes(kept) ? kept : spec.bitDepths[0]);
      depth.disabled = spec.bitDepths.length < 2;
      this._buildEncodingControls(format, spec);
    }

    _clearEncodingControls() {
      for (const control of this._encodingControls) control.destroy();
      this._encodingControls = [];
      this._elements.exportEncoding.replaceChildren();
    }

    _buildEncodingControls(format, spec) {
      this._clearEncodingControls();
      const values = this._encoding[format];
      const host = this._elements.exportEncoding;
      const lossyControls = [];
      // JPEG XL: distance 0 is lossless (user direction, 2026-11-06). Lossless
      // moves the distance to 0; a distance above 0 clears Lossless, and 0
      // sets it. The distance slider stays live.
      const coupled = format === 'jxl' && 'distance' in spec.settings && 'lossless' in spec.settings;
      const fallbackDistance = coupled ? Number(spec.settings.distance[2]) || 1 : 0;
      let lastLossy = coupled && Number(values.distance) > 0 ? Number(values.distance) : fallbackDistance;
      let losslessBox = null;
      let distanceControl = null;
      if (coupled) {
        if (values.lossless === true) values.distance = 0;
        else if (Number(values.distance) === 0) values.lossless = true;
      }
      const syncLossless = () => {
        const off = values.lossless === true;
        if (coupled) {
          if (losslessBox) losslessBox.checked = off;
          if (distanceControl) distanceControl.sync(values.distance);
        }
        for (const {control, element} of lossyControls) {
          if (control) {
            control.setDisabled(off, LOSSLESS_REASON);
          } else {
            element.disabled = off;
            if (off) element.title = LOSSLESS_REASON;
            else element.removeAttribute('title');
          }
        }
      };
      for (const [name, [kind, allowed, fallback]] of Object.entries(spec.settings)) {
        const id = `exportEncoding-${format}-${name}`;
        const text = SETTING_LABELS[name] || name;
        if (kind === 'boolean') {
          const label = this._document.createElement('label');
          label.className = 'toggle';
          const input = this._document.createElement('input');
          input.type = 'checkbox';
          input.id = id;
          input.checked = Boolean(values[name]);
          if (coupled && name === 'lossless') losslessBox = input;
          input.addEventListener('change', () => {
            values[name] = input.checked;
            if (coupled && name === 'lossless') {
              if (input.checked) {
                if (Number(values.distance) > 0) lastLossy = Number(values.distance);
                values.distance = 0;
              } else {
                values.distance = lastLossy;
              }
            }
            syncLossless();
          });
          const span = this._document.createElement('span');
          span.textContent = text;
          label.append(input, span);
          host.append(label);
        } else if (kind === 'choice') {
          const label = this._document.createElement('label');
          label.append(text);
          const select = this._document.createElement('select');
          select.id = id;
          for (const value of allowed) {
            const option = this._document.createElement('option');
            option.value = value;
            option.textContent = CHOICE_LABELS[value] || value;
            if (CHOICE_HOVER[value]) option.title = CHOICE_HOVER[value];
            select.append(option);
          }
          select.value = String(values[name]);
          select.addEventListener('change', () => {
            values[name] = select.value;
          });
          label.append(select);
          host.append(label);
          if (LOSSY_SETTINGS.has(name)) lossyControls.push({element: select});
        } else {
          const step = RANGE_STEPS[name] || 1;
          const digits = step < 1 ? 1 : 0;
          const {row, input, output} = this._RangeControl.createRow(this._document, {
            id, label: text, min: allowed[0], max: allowed[1], step, value: values[name],
          });
          const control = new this._RangeControl({
            input,
            output,
            read: () => values[name],
            write: value => {
              values[name] = Number(Number(value).toFixed(digits));
              if (coupled && name === 'distance') {
                if (values.distance > 0) lastLossy = values.distance;
                const lossless = values.distance === 0;
                if (lossless !== (values.lossless === true)) {
                  values.lossless = lossless;
                  if (losslessBox) losslessBox.checked = lossless;
                }
              }
            },
            preview: () => {},
            commit: () => {},
            format: value => Number(value).toFixed(digits),
            reset: fallback,
          });
          this._encodingControls.push(control);
          host.append(row);
          if (coupled && name === 'distance') distanceControl = control;
          else if (LOSSY_SETTINGS.has(name)) lossyControls.push({control});
        }
      }
      const formatHelp = FORMAT_HELP[format] || '';
      const formatSelect = this._elements.exportFormat;
      if (formatSelect) {
        formatSelect.title = formatHelp;
        const label = formatSelect.closest?.('label');
        if (label) label.title = formatHelp;
      }
      syncLossless();
    }

    prepareTargets(items) {
      if (!Array.isArray(items)) throw new TypeError('export targets must be an array');
      if (!this._targetState) return this._prepareTargets(items);
      // Put the open frame's live edits into the saved edits, so the flush
      // before the request sends them.
      this._targetState.saveCurrent();
      return items.map(item => ({id: item.id}));
    }

    async cancel() {
      if (!this._active || this._cancelRequested) return;
      this._cancelRequested = true;
      if (this._elements.exportCancelButton) {
        this._elements.exportCancelButton.disabled = true;
      }
      this._elements.exportStatus.textContent = 'Cancelling export…';
      try {
        await this._request('/api/export/cancel', {});
      } catch (error) {
        this._elements.exportStatus.textContent = error instanceof Error ? error.message : String(error);
      }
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
      this._cancelRequested = false;
      this._elements.exportButton.disabled = true;
      if (this._elements.exportCancelButton) {
        this._elements.exportCancelButton.classList.remove('hidden');
        this._elements.exportCancelButton.disabled = false;
      }
      this._elements.exportStatus.textContent = `Exporting ${items.length} image${items.length === 1 ? '' : 's'} at full resolution…`;
      this._elements.exportResults.replaceChildren();
      try {
        if (this._flushState && !(await this._flushState())) {
          this._elements.exportStatus.textContent =
            'Could not save your edits to the server. Nothing was exported.';
          return;
        }
        if (this._cancelRequested) {
          this._elements.exportStatus.textContent = 'Export cancelled.';
          return;
        }
        const payload = this._serializeRequest({
          folder: this._elements.exportFolder.value.trim(),
          format: this._elements.exportFormat.value,
          bit_depth: Number(this._elements.exportBitDepth.value),
          // RGB, or Nikon Scan's Grayscale (2026-11-13)
          color: this._elements.exportColor.value,
          encoding: this.encodingFor(this._elements.exportFormat.value),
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
        this._cancelRequested = false;
        this._elements.exportButton.disabled = false;
        if (this._elements.exportCancelButton) {
          this._elements.exportCancelButton.classList.add('hidden');
          this._elements.exportCancelButton.disabled = false;
        }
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
