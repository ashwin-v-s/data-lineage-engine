(() => {
  'use strict';

  const MAX_FILES = 500;
  const MAX_SCAN_FILE_BYTES = 2 * 1024 * 1024;
  const MAX_INGEST_FILE_BYTES = 512 * 1024;
  const MAX_TOTAL_BYTES = 25 * 1024 * 1024;
  const MAX_BUNDLE_JSON_BYTES = 850_000;
  const ignoredDirectories = new Set(['.git', 'node_modules', '.venv', 'venv', '__pycache__']);
  const $ = (selector) => document.querySelector(selector);
  const chooseButton = $('#chooseFolderButton');
  const status = $('#folderScanStatus');
  const list = $('#folderFileList');
  const preview = $('#folderFilePreview');
  const previewButton = $('#previewLocalFileButton');
  const previewFolderButton = $('#previewFolderButton');
  const ingestButton = $('#ingestFolderButton');
  if (!chooseButton || !status || !list) return;

  let rootHandle = null;
  let files = [];
  let selectedPath = '';
  let selectedFile = null;
  let previewedFolderBundle = null;
  let busy = false;

  const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (char) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  })[char]);
  const extension = (path) => {
    const name = path.split('/').pop() || '';
    const dot = name.lastIndexOf('.');
    return dot < 0 ? '' : name.slice(dot).toLowerCase();
  };
  const formatBytes = (size) => size < 1024 ? `${size} B`
    : size < 1024 * 1024 ? `${(size / 1024).toFixed(1)} KB`
      : `${(size / (1024 * 1024)).toFixed(2)} MB`;
  const digest = async (file) => {
    if (!crypto?.subtle) throw new Error('Secure SHA-256 hashing is unavailable in this browser. Open Kairos on localhost or HTTPS.');
    const bytes = await file.arrayBuffer();
    const hash = await crypto.subtle.digest('SHA-256', bytes);
    return [...new Uint8Array(hash)].map((byte) => byte.toString(16).padStart(2, '0')).join('');
  };
  const setBusy = (value) => {
    busy = value;
    chooseButton.disabled = value;
    previewButton.disabled = value || !selectedFile;
    if (previewFolderButton) previewFolderButton.disabled = value || !rootHandle || !files.length;
    ingestButton.disabled = value || !rootHandle || !files.length;
  };

  async function walk(directory, prefix = '') {
    const entries = [];
    for await (const [name, handle] of directory.entries()) {
      if (handle.kind === 'directory') {
        if (ignoredDirectories.has(name.toLowerCase())) continue;
        entries.push(...await walk(handle, prefix ? `${prefix}/${name}` : name));
        continue;
      }
      const path = prefix ? `${prefix}/${name}` : name;
      const file = await handle.getFile();
      entries.push({ path, handle, file, size_bytes: file.size, modified_at: file.lastModified ? new Date(file.lastModified).toISOString() : null, format: extension(path).slice(1) || 'unknown' });
      if (entries.length > MAX_FILES) throw new Error(`This folder has more than ${MAX_FILES} files. Select a smaller project folder.`);
    }
    return entries;
  }

  function renderList() {
    const query = ($('#folderFilter')?.value || '').trim().toLowerCase();
    const shown = files.filter((entry) => !query || `${entry.path} ${entry.format}`.toLowerCase().includes(query));
    if (!shown.length) {
      list.innerHTML = `<div class="folder-empty">${files.length ? 'No files match this filter.' : 'Choose a folder to view its file tree.'}</div>`;
      return;
    }
    list.innerHTML = `<ul class="folder-file-tree">${shown.map((entry) => {
      const depth = entry.path.split('/').length - 1;
      return `<li style="--depth:${depth}"><button class="folder-file-row" type="button" data-folder-path="${escapeHtml(entry.path)}" aria-pressed="${entry.path === selectedPath}"><span>${escapeHtml(entry.path)}</span><small>${escapeHtml(entry.format.toUpperCase())} · ${formatBytes(entry.size_bytes)}</small></button></li>`;
    }).join('')}</ul>`;
  }

  async function chooseFolder() {
    if (!('showDirectoryPicker' in window)) {
      status.textContent = 'This browser does not support secure folder selection. Use the existing single-file import or open Kairos in Edge or Chrome.';
      return;
    }
    try {
      rootHandle = await window.showDirectoryPicker({ mode: 'read' });
      setBusy(true);
      status.textContent = `Scanning the selected folder “${rootHandle.name}”…`;
      files = await walk(rootHandle);
      previewedFolderBundle = null;
      let total = 0;
      for (const entry of files) {
        total += entry.size_bytes;
        if (entry.size_bytes > MAX_SCAN_FILE_BYTES) {
          entry.scan_warning = `Skipped hash: file exceeds ${formatBytes(MAX_SCAN_FILE_BYTES)} scan limit`;
          continue;
        }
        if (total > MAX_TOTAL_BYTES) {
          entry.scan_warning = `Skipped hash: folder exceeds ${formatBytes(MAX_TOTAL_BYTES)} hash budget`;
          continue;
        }
        entry.sha256 = await digest(entry.file);
      }
      selectedPath = '';
      selectedFile = null;
      preview.hidden = true;
      renderList();
      status.textContent = `Scanned ${files.length} files in “${rootHandle.name}”. The entire folder is ready to preview or ingest as one batch. Nothing has been uploaded.`;
    } catch (error) {
      if (error?.name !== 'AbortError') status.textContent = `Folder scan failed: ${error.message || 'The selected folder could not be read.'}`;
    } finally {
      setBusy(false);
    }
  }

  async function selectFile(path) {
    const entry = files.find((candidate) => candidate.path === path);
    if (!entry) return;
    selectedPath = path;
    selectedFile = entry;
    renderList();
    preview.hidden = true;
    setBusy(false);
  }

  async function previewSelected() {
    if (!selectedFile) return;
    setBusy(true);
    try {
      if (selectedFile.size_bytes > MAX_SCAN_FILE_BYTES) throw new Error(`Files larger than ${formatBytes(MAX_SCAN_FILE_BYTES)} cannot be previewed in this demo.`);
      const content = await selectedFile.file.text();
      preview.hidden = false;
      preview.innerHTML = `<h3>${escapeHtml(selectedFile.path)}</h3><p>Local preview only. This content has not been sent to Kairos.</p><p>${escapeHtml(selectedFile.format.toUpperCase())} · ${formatBytes(selectedFile.size_bytes)} · SHA-256 ${escapeHtml(selectedFile.sha256 || 'not computed')}</p><pre class="folder-preview-content">${escapeHtml(content.slice(0, 60_000))}${content.length > 60_000 ? '\n… preview truncated …' : ''}</pre>`;
      status.textContent = `Previewing ${selectedFile.path}. Content remains local until you choose Ingest selected file.`;
    } catch (error) {
      status.textContent = `Preview failed: ${error.message}`;
    } finally {
      setBusy(false);
    }
  }

  function makeFileGraph(entry, content) {
    return {
      contract_version: 'kairos.ingest.v1',
      source: { kind: 'local_file', ref: `${rootHandle.name}/${entry.path}` },
      assets: [{
        id: `local-file:${entry.sha256 || entry.path}`,
        namespace: 'local-folder',
        name: entry.path.split('/').pop(),
        qualified_name: `file://${rootHandle.name}/${entry.path}`,
        type: 'file',
        kind: 'source',
        metadata: {
          path: entry.path,
          root_folder: rootHandle.name,
          format: entry.format,
          size_bytes: entry.size_bytes,
          modified_at: entry.modified_at,
          sha256: entry.sha256 || null,
          original_content: content,
          imported_by: 'user-selected local folder file',
        },
      }],
      relationships: [],
    };
  }

  const describeFailure = (detail, fallback) => {
    if (typeof detail === 'string' && detail.trim()) return detail;
    const message = detail && typeof detail === 'object' ? detail.message : '';
    const diagnostics = Array.isArray(detail?.diagnostics) ? detail.diagnostics : [];
    const reasons = diagnostics
      .map((item) => (typeof item === 'string' ? item : item?.message || item?.code || ''))
      .filter(Boolean).slice(0, 3);
    return [message || fallback, reasons.length ? `(${reasons.join('; ')})` : ''].filter(Boolean).join(' ');
  };

  async function postPreviewAndCommit(kind, filename, content) {
    const common = { kind, filename, content };
    const previewResponse = await fetch('/api/v1/ingest/preview', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(common), credentials: 'same-origin',
    });
    const previewResult = await previewResponse.json().catch(() => ({}));
    if (!previewResponse.ok || !previewResult.ok) {
      throw new Error(describeFailure(previewResult.detail, `Preview failed (${previewResponse.status}).`));
    }
    if (!previewResult.commit_ready) throw new Error(previewResult.commit_blocker || 'Import storage is not installed.');
    status.textContent = `Preview found ${previewResult.preview.assets} asset(s) and ${previewResult.preview.relationships} relationship(s). Saving the complete batch…`;
    const response = await fetch('/api/v1/ingest/commit', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...common, idempotency_key: crypto.randomUUID() }), credentials: 'same-origin',
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok || !result.ok) {
      throw new Error(describeFailure(result.detail, `Import failed (${response.status}).`));
    }
    return result;
  }

  async function readFolderBundle() {
    const bundleFiles = [];
    for (const entry of [...files].sort((a, b) => a.path.localeCompare(b.path))) {
      if (entry.size_bytes > MAX_INGEST_FILE_BYTES) throw new Error(`${entry.path} exceeds the ${formatBytes(MAX_INGEST_FILE_BYTES)} per-file limit. No files were uploaded; choose a smaller folder.`);
      const bytes = await entry.file.arrayBuffer();
      let content = '';
      let binary = false;
      try { content = new TextDecoder('utf-8', { fatal: true }).decode(bytes); }
      catch (_) { binary = true; }
      bundleFiles.push({ path: entry.path, content, binary, size_bytes: entry.size_bytes, sha256: entry.sha256 || null });
    }
    const content = { files: bundleFiles };
    const encoded = JSON.stringify({ kind: 'folder_bundle', filename: rootHandle.name, content });
    if (new TextEncoder().encode(encoded).length > MAX_BUNDLE_JSON_BYTES) {
      throw new Error(`The combined folder request exceeds ${formatBytes(MAX_BUNDLE_JSON_BYTES)}. No files were uploaded; choose a smaller folder.`);
    }
    return content;
  }

  async function previewFolder() {
    if (!rootHandle || !files.length) return;
    setBusy(true);
    try {
      const content = await readFolderBundle();
      const response = await fetch('/api/v1/ingest/preview', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ kind: 'folder_bundle', filename: rootHandle.name, content }), credentials: 'same-origin',
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || !result.ok) throw new Error(describeFailure(result.detail, `Folder preview failed (${response.status}).`));
      if (!result.commit_ready) throw new Error(result.commit_blocker || 'Import storage is not installed.');
      previewedFolderBundle = content;
      const warnings = result.preview.warnings || [];
      preview.hidden = false;
      preview.innerHTML = `<h3>${escapeHtml(rootHandle.name)} · ${files.length} files</h3><p>Combined preview: ${Number(result.preview.assets)} assets, ${Number(result.preview.relationships)} declared relationships${result.preview.dbt_runs?`, and ${Number(result.preview.dbt_runs)} dbt run artifact(s)`:``}.</p><pre class="folder-preview-content">${files.map((entry) => `${escapeHtml(entry.path)} · ${formatBytes(entry.size_bytes)} · ${escapeHtml(entry.format.toUpperCase())}`).join('\n')}</pre>${warnings.length ? `<ul class="preview-issues">${warnings.map((warning) => `<li class="warning">${escapeHtml(warning.message)}</li>`).join('')}</ul>` : '<p>All files passed adapter validation. Nothing has been committed yet.</p>'}`;
      status.textContent = `Preview passed for all ${files.length} files. Ingest entire folder commits them together.`;
    } catch (error) {
      previewedFolderBundle = null;
      status.textContent = `Folder preview failed: ${error.message || 'Unknown server error.'} Nothing was committed.`;
    } finally {
      setBusy(false);
    }
  }

  async function ingestFolder() {
    if (!rootHandle || !files.length) return;
    setBusy(true);
    try {
      const content = previewedFolderBundle || await readFolderBundle();
      preview.hidden = true;
      const result = await postPreviewAndCommit('folder_bundle', rootHandle.name, content);
      status.textContent = `Imported all ${files.length} files from “${rootHandle.name}” together (${result.summary.persisted_assets} assets, ${result.summary.persisted_relationships || 0} relationships${result.summary.persisted_dbt_runs?`, ${result.summary.persisted_dbt_runs} dbt run(s)`:``}) in one atomic batch.`;
      previewedFolderBundle = null;
      document.dispatchEvent(new CustomEvent('kairos:local-folder-imported', { detail: { importId: result.import_id, files: files.length } }));
    } catch (error) {
      previewedFolderBundle = null;
      status.textContent = `Folder batch failed: ${error.message || 'Unknown server error.'} No partial batch was committed.`;
    } finally {
      setBusy(false);
    }
  }

  chooseButton.addEventListener('click', chooseFolder);
  $('#folderFilter')?.addEventListener('input', renderList);
  list.addEventListener('click', (event) => {
    const button = event.target.closest('[data-folder-path]');
    if (button) selectFile(button.dataset.folderPath);
  });
  previewButton.addEventListener('click', previewSelected);
  previewFolderButton?.addEventListener('click', previewFolder);
  ingestButton.addEventListener('click', ingestFolder);
})();
