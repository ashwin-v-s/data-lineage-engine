# M3 (Ashwin) - TODO List

## ✅ DONE (Just Now)
- Enhanced `scripts/backfill_embeddings.py`
- Added `OPENAI_API_KEY` to `.env.example`
- **P0.2: Auto re-embedding service** ✅ PUSHED (commit b894644)
- **P0.3: Search UI with mode selector** ✅ PUSHED (commit 34cd8ed)

## 🔥 P0 - DO NOW (WAITING FOR DATABASE_URL)

### 1. Make Semantic Search Live (30 mins)
**Status:** ✅ OPENAI_API_KEY added | ⏳ Waiting for DATABASE_URL from M2

```bash
# ✅ DONE: Added OpenAI key to .env
# ⏳ WAITING: DATABASE_URL from M2 (@AnaaMorr)

# Once DATABASE_URL is received:

# 1. Verify setup
python scripts/verify_m3_setup.py

# 2. Apply migration 0021
python scripts/apply_migration_0021.py

# 3. Run backfill
python scripts/backfill_embeddings.py --dry-run
python scripts/backfill_embeddings.py --limit 5
python scripts/backfill_embeddings.py

# 4. Verify it works
python scripts/verify_m3_setup.py

# 5. Test API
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


---

## 🛠️ Helper Scripts Created

**Location:** `scripts/`

1. **`apply_migration_0021.py`** - Applies embedding diagnostics migration
2. **`verify_m3_setup.py`** - Checks if everything is ready
3. **`backfill_embeddings.py`** - Generates embeddings (already exists, enhanced)

---

## 📋 Checklist

- [x] Code complete (all 3 P0 tasks)
- [x] OPENAI_API_KEY added to .env
- [x] Reply to M4 with status
- [ ] Get DATABASE_URL from M2 (@AnaaMorr)
- [ ] Apply migration 0021
- [ ] Run backfill script
- [ ] Verify semantic search works
- [ ] Take demo screenshots

---

## 🚀 Once DATABASE_URL Received:

**Total time: ~20 minutes**

1. Run `python scripts/verify_m3_setup.py` → Check current state
2. Run `python scripts/apply_migration_0021.py` → 2 mins
3. Run `python scripts/backfill_embeddings.py` → 10-15 mins
4. Run `python scripts/verify_m3_setup.py` → Confirm everything works
5. Test API endpoint → Verify 200 response
6. Take screenshots → For demo
7. Reply to M4 → "✅ Semantic search live"

---

**Next:** Waiting for M2's DATABASE_URL response
