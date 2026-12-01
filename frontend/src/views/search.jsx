/**
 * frontend/src/views/search.jsx
 * ──────────────────────────────
 * Catalog search page with keyword/semantic/hybrid modes
 */

import React, { useState } from 'react';
import SearchBar from '../components/SearchBar';

const SearchView = () => {
  const [searchResults, setSearchResults] = useState([]);
  const [currentMode, setCurrentMode] = useState('hybrid');

  const handleSearch = (results) => {
    setSearchResults(results);
  };

  const handleModeChange = (mode) => {
    setCurrentMode(mode);
  };

  const handleResultClick = (result) => {
    // Navigate to asset detail view
    window.location.href = `#asset=${result.id}`;
  };

  return (
    <div className="search-view" style={{ padding: '24px', maxWidth: '1400px', margin: '0 auto' }}>
      <div className="search-header" style={{ marginBottom: '32px' }}>
        <h1 style={{ margin: '0 0 8px 0', fontSize: '28px', fontWeight: '700' }}>
          Catalog Search
        </h1>
        <p style={{ margin: 0, fontSize: '15px', color: 'var(--ink-secondary, #6b7280)' }}>
          Search datasets using keyword matching, semantic similarity, or hybrid mode.
        </p>
      </div>

      <SearchBar 
        onSearch={handleSearch}
        onModeChange={handleModeChange}
      />

      {searchResults.length > 0 && (
        <div className="search-info" style={{ marginTop: '24px', padding: '16px', background: 'var(--info-bg, #eff6ff)', borderRadius: '8px', border: '1px solid #bfdbfe' }}>
          <strong style={{ color: 'var(--accent, #3b82f6)' }}>
            💡 Why these results?
          </strong>
          <p style={{ margin: '8px 0 0 0', fontSize: '14px', lineHeight: '1.6', color: 'var(--ink, #1f2937)' }}>
            {currentMode === 'keyword' && 'Results matched your query in the dataset name, schema, or description.'}
            {currentMode === 'semantic' && 'Results are ranked by semantic similarity using AI embeddings. Similar concepts match even without exact words.'}
            {currentMode === 'hybrid' && 'Results combine keyword matching (70%) and semantic similarity (30%) for the best of both approaches.'}
          </p>
        </div>
      )}
    </div>
  );
};

export default SearchView;
