/**
 * frontend/src/components/GitHubFileImport.jsx
 * ───────────────────────────────────────────────
 * GitHub file browser with import functionality for Demo 4
 * 
 * Features:
 * - Browse repository files
 * - Select files for import
 * - Preview files
 * - Import selected files into catalog
 */

import React, { useState, useEffect } from 'react';
import './GitHubFileImport.css';

const GitHubFileImport = () => {
  const [repo, setRepo] = useState('ashwin-v-s/data-lineage-engine');
  const [branch, setBranch] = useState('main');
  const [files, setFiles] = useState([]);
  const [selectedFiles, setSelectedFiles] = useState(new Set());
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [error, setError] = useState(null);
  const [previewFile, setPreviewFile] = useState(null);
  const [importResults, setImportResults] = useState([]);

  // Fetch files from GitHub public API
  const fetchFiles = async () => {
    if (!repo.trim()) {
      setError('Please enter a repository');
      return;
    }

    setLoading(true);
    setError(null);
    setFiles([]);

    try {
      const [owner, repoName] = repo.split('/');
      
      // Using GitHub public API to get file tree
      const response = await fetch(
        `https://api.github.com/repos/${owner}/${repoName}/git/trees/${branch}?recursive=1`,
        {
          headers: {
            'Accept': 'application/vnd.github.v3+json'
          }
        }
      );

      if (!response.ok) {
        throw new Error(`GitHub API error: ${response.status}`);
      }

      const data = await response.json();
      
      // Filter for SQL, JSON, YAML, MD files
      const relevantFiles = (data.tree || []).filter(item => 
        item.type === 'blob' && 
        /\\.(sql|json|ya?ml|md)$/i.test(item.path)
      );

      setFiles(relevantFiles);
    } catch (err) {
      console.error('Failed to fetch files:', err);
      setError(err.message || 'Failed to fetch repository files');
    } finally {
      setLoading(false);
    }
  };

  // Preview file content
  const handlePreview = async (file) => {
    setLoading(true);
    try {
      const [owner, repoName] = repo.split('/');
      const response = await fetch(
        `https://api.github.com/repos/${owner}/${repoName}/contents/${file.path}?ref=${branch}`,
        {
          headers: {
            'Accept': 'application/vnd.github.v3.raw'
          }
        }
      );

      if (!response.ok) {
        throw new Error('Failed to fetch file content');
      }

      const content = await response.text();
      setPreviewFile({ ...file, content });
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  // Toggle file selection
  const toggleFile = (filePath) => {
    setSelectedFiles(prev => {
      const next = new Set(prev);
      if (next.has(filePath)) {
        next.delete(filePath);
      } else {
        next.add(filePath);
      }
      return next;
    });
  };

  // Import selected files
  const handleImport = async () => {
    if (selectedFiles.size === 0) {
      setError('Please select at least one file');
      return;
    }

    setImporting(true);
    setError(null);
    const results = [];

    for (const filePath of selectedFiles) {
      const file = files.find(f => f.path === filePath);
      if (!file) continue;

      try {
        // Fetch file content
        const [owner, repoName] = repo.split('/');
        const response = await fetch(
          `https://api.github.com/repos/${owner}/${repoName}/contents/${file.path}?ref=${branch}`,
          {
            headers: {
              'Accept': 'application/vnd.github.v3.raw'
            }
          }
        );

        if (!response.ok) {
          throw new Error('Failed to fetch file');
        }

        const content = await response.text();

        // Determine file kind
        const ext = file.path.split('.').pop().toLowerCase();
        let kind = 'sql_file';
        if (ext === 'json') kind = 'metadata_graph';
        if (ext === 'yml' || ext === 'yaml') kind = 'dbt_manifest';

        // TODO: Call Kairos import API
        // For now, just simulate success
        results.push({
          file: file.path,
          status: 'success',
          message: 'File imported successfully (simulation)'
        });

        console.log(`Imported ${file.path}:`, { kind, size: content.length });
      } catch (err) {
        results.push({
          file: file.path,
          status: 'error',
          message: err.message
        });
      }
    }

    setImportResults(results);
    setImporting(false);
    setSelectedFiles(new Set());
  };

  return (
    <div className="github-file-import">
      <div className="import-header">
        <h2>🔗 GitHub File Import</h2>
        <p>Browse and import SQL, JSON, YAML, and Markdown files from GitHub</p>
      </div>

      <div className="repo-input-section">
        <div className="input-group">
          <label>Repository (owner/repo)</label>
          <input
            type="text"
            value={repo}
            onChange={(e) => setRepo(e.target.value)}
            placeholder="owner/repository"
            disabled={loading}
          />
        </div>

        <div className="input-group">
          <label>Branch</label>
          <input
            type="text"
            value={branch}
            onChange={(e) => setBranch(e.target.value)}
            placeholder="main"
            disabled={loading}
          />
        </div>

        <button 
          onClick={fetchFiles}
          disabled={loading || !repo.trim()}
          className="btn-primary"
        >
          {loading ? '⏳ Loading...' : '🔍 Browse Files'}
        </button>
      </div>

      {error && (
        <div className="error-message">
          ⚠️ {error}
        </div>
      )}

      {files.length > 0 && (
        <div className="files-section">
          <div className="files-header">
            <h3>📁 Files ({files.length})</h3>
            <div className="selection-info">
              {selectedFiles.size > 0 && (
                <>
                  <span>{selectedFiles.size} selected</span>
                  <button
                    onClick={handleImport}
                    disabled={importing}
                    className="btn-import"
                  >
                    {importing ? '⏳ Importing...' : '📥 Import Selected'}
                  </button>
                </>
              )}
            </div>
          </div>

          <div className="file-list">
            {files.map((file) => (
              <div key={file.path} className="file-item">
                <input
                  type="checkbox"
                  checked={selectedFiles.has(file.path)}
                  onChange={() => toggleFile(file.path)}
                  disabled={importing}
                />
                <div className="file-info">
                  <span className="file-name">{file.path}</span>
                  <span className="file-size">{(file.size / 1024).toFixed(2)} KB</span>
                </div>
                <button
                  onClick={() => handlePreview(file)}
                  className="btn-preview"
                  disabled={loading}
                >
                  👁️ Preview
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {previewFile && (
        <div className="preview-modal" onClick={() => setPreviewFile(null)}>
          <div className="preview-content" onClick={(e) => e.stopPropagation()}>
            <div className="preview-header">
              <h3>📄 {previewFile.path}</h3>
              <button onClick={() => setPreviewFile(null)}>✕</button>
            </div>
            <pre className="preview-code">{previewFile.content}</pre>
          </div>
        </div>
      )}

      {importResults.length > 0 && (
        <div className="import-results">
          <h3>📊 Import Results</h3>
          {importResults.map((result, idx) => (
            <div key={idx} className={`result-item ${result.status}`}>
              <span>{result.status === 'success' ? '✅' : '❌'}</span>
              <span className="result-file">{result.file}</span>
              <span className="result-message">{result.message}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default GitHubFileImport;
