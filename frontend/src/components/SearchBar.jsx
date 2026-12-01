/**
 * frontend/src/components/SearchBar.jsx
 * ─────────────────────────────────────────
 * Hybrid search bar with keyword/semantic/hybrid mode selector.
 * 
 * Features:
 * - Keyword/semantic/hybrid dropdown
 * - "Why matched" label (keyword hit vs vector similarity)
 * - Honest fallback when semantic unavailable
 */

import React, { useState, useEffect } from 'react';
import './SearchBar.css';

const SearchBar = ({ onSearch, onModeChange }) => {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState('hybrid');
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [semanticAvailable, setSemanticAvailable] = useState(null);

  // Check if semantic search is ready
  useEffect(() => {
    checkSemanticAvailability();
  }, []);

  const checkSemanticAvailability = async () => {
    try {
      const response = await fetch('/api/v1/search/hybrid?q=test&mode=semantic&page_size=1', {
        credentials: 'same-origin'
      });
      
      if (response.status === 503) {
        setSemanticAvailable(false);
        setMode('keyword'); // Fallback to keyword
      } else if (response.ok) {
        setSemanticAvailable(true);
      }
    } catch (err) {
      console.warn('Could not check semantic availability:', err);
      setSemanticAvailable(false);
    }
  };

  const handleSearch = async () => {
    if (!query.trim()) {
      setResults([]);
      return;
    }

    setLoading(true);
    setError(null);

    try {
      const response = await fetch(
        `/api/v1/search/hybrid?q=${encodeURIComponent(query)}&mode=${mode}&page=1&page_size=20`,
        { credentials: 'same-origin' }
      );

      if (response.status === 503 && (mode === 'semantic' || mode === 'hybrid')) {
        setError('Semantic search is not available yet. Run the embedding backfill script first.');
        setSemanticAvailable(false);
        setMode('keyword');
        return;
      }

      if (!response.ok) {
        throw new Error(`Search failed with status ${response.status}`);
      }

      const data = await response.json();
      setResults(data.results || []);
      
      if (onSearch) {
        onSearch(data.results || []);
      }
    } catch (err) {
      console.error('Search error:', err);
      setError(err.message || 'Search failed');
    } finally {
      setLoading(false);
    }
  };

  const handleModeChange = (newMode) => {
    if (newMode === 'semantic' && semanticAvailable === false) {
      setError('Semantic search requires embedding generation. Run scripts/backfill_embeddings.py first.');
      return;
    }
    
    setMode(newMode);
    
    if (onModeChange) {
      onModeChange(newMode);
    }
    
    // Re-run search if there's a query
    if (query.trim()) {
      setTimeout(handleSearch, 100);
    }
  };

  const handleKeyPress = (e) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  const getMatchReason = (result) => {
    // Determine why this result matched
    if (!result) return '';
    
    if (mode === 'keyword' || !result.semantic_score) {
      return 'keyword match';
    }
    
    if (mode === 'semantic') {
      const similarity = Math.round((result.semantic_score || 0) * 100);
      return `semantic similarity: ${similarity}%`;
    }
    
    // Hybrid mode
    if (result.keyword_score && result.semantic_score) {
      return 'keyword + semantic match';
    } else if (result.keyword_score) {
      return 'keyword match';
    } else if (result.semantic_score) {
      const similarity = Math.round((result.semantic_score || 0) * 100);
      return `semantic similarity: ${similarity}%`;
    }
    
    return 'match';
  };

  return (
    <div className="search-bar-container">
      <div className="search-bar">
        <div className="search-input-wrapper">
          <input
            type="text"
            className="search-input"
            placeholder="Search datasets..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyPress={handleKeyPress}
            disabled={loading}
          />
          <button 
            className="search-button" 
            onClick={handleSearch}
            disabled={loading || !query.trim()}
          >
            {loading ? 'Searching...' : 'Search'}
          </button>
        </div>

        <div className="search-mode-selector">
          <label>Search mode:</label>
          <select 
            value={mode} 
            onChange={(e) => handleModeChange(e.target.value)}
            disabled={loading}
          >
            <option value="keyword">Keyword</option>
            <option value="semantic" disabled={semanticAvailable === false}>
              Semantic {semanticAvailable === false ? '(not ready)' : ''}
            </option>
            <option value="hybrid" disabled={semanticAvailable === false}>
              Hybrid {semanticAvailable === false ? '(not ready)' : ''}
            </option>
          </select>
        </div>
      </div>

      {error && (
        <div className="search-error">
          <strong>⚠ {error}</strong>
          {semanticAvailable === false && (
            <p className="search-fallback-message">
              Keyword search is available. To enable semantic and hybrid search, run:
              <code>python scripts/backfill_embeddings.py</code>
            </p>
          )}
        </div>
      )}

      {results.length > 0 && (
        <div className="search-results">
          <div className="search-results-header">
            <h3>Found {results.length} results</h3>
            <span className="search-mode-label">Mode: {mode}</span>
          </div>
          
          <div className="search-results-list">
            {results.map((result) => (
              <div key={result.id} className="search-result-item">
                <div className="result-main">
                  <h4 className="result-name">{result.name}</h4>
                  {result.schema && (
                    <span className="result-schema">{result.schema}</span>
                  )}
                </div>
                
                {result.description && (
                  <p className="result-description">{result.description}</p>
                )}
                
                <div className="result-meta">
                  <span className="result-match-reason">
                    {getMatchReason(result)}
                  </span>
                  
                  {result.owner && (
                    <span className="result-owner">Owner: {result.owner}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {!loading && query && results.length === 0 && !error && (
        <div className="search-no-results">
          <p>No results found for "{query}"</p>
        </div>
      )}
    </div>
  );
};

export default SearchBar;
