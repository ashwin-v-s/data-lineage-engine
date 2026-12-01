# M3 (Ashwin) - TODO List

## ✅ DONE (Just Now)
- Enhanced `scripts/backfill_embeddings.py`
- Added `OPENAI_API_KEY` to `.env.example`

## 🔥 P0 - DO NOW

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

### 2. Keep Vectors Current (2 hrs)
Create `backend/app/services/embedding_service.py`
- Re-embed on metadata edit
- If embedding fails, keep old vector + log error
- Never silent staleness

### 3. Search UI (1 hr)  
Add to `frontend/` files:
- Keyword/semantic/hybrid selector
- "Why matched" label (keyword vs vector)
- Honest fallback message

## 📝 P1/P2 - Later

4. Saved searches + collections (migration 0020)
5. Manual lineage editing with audit
6. Asset README long-form docs

---
**Next:** Run the backfill script!
