# M3 (Ashwin) - TODO List

## ✅ DONE (Just Now)
- Enhanced `scripts/backfill_embeddings.py`
- Added `OPENAI_API_KEY` to `.env.example`
- **P0.2: Auto re-embedding service** ✅ PUSHED (commit b894644)
- **P0.3: Search UI with mode selector** ✅ PUSHED (commit 34cd8ed)

## 🔥 P0 - DO NOW (CODE COMPLETE - JUST RUN IT!)

### 1. Make Semantic Search Live (30 mins)
```bash
# Add your OpenAI key to .env
OPENAI_API_KEY=sk-...

# Run backfill
python scripts/backfill_embeddings.py --dry-run
python scripts/backfill_embeddings.py --limit 5
python scripts/backfill_embeddings.py

# Test it works
curl "http://localhost:8000/api/v1/search/hybrid?q=test&mode=semantic"
```

### 2. ✅ Keep Vectors Current (DONE - PUSHED)
**Code added:**
- `backend/app/services/embedding_service.py` - Auto re-embed service
- `backend/migrations/0021_m3_embedding_diagnostics.sql` - Tracking table
- Hooked into `metadata.py` description updates

**What it does:**
- Re-embeds on metadata edit
- If embedding fails, keeps old vector + logs diagnostic
- Never silent staleness

### 3. ✅ Search UI (DONE - PUSHED)
**Code added:**
- `frontend/src/components/SearchBar.jsx` - Search component
- `frontend/src/components/SearchBar.css` - Styling
- `frontend/src/views/search.jsx` - Search page

**Features:**
- Keyword/semantic/hybrid selector dropdown
- "Why matched" label (keyword hit vs semantic similarity %)
- Honest fallback message when semantic unavailable
- Auto-detects if embeddings are ready

## 📝 P1/P2 - Later

4. Saved searches + collections (migration 0020)
5. Manual lineage editing with audit
6. Asset README long-form docs

---
**Next:** Run the backfill script!
