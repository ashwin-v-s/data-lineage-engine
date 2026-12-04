# M3 Demo Screenshots Checklist

## 📸 Screenshots Needed for Demo

### **Demo 1: Backend - Semantic Search Working**

#### Screenshot 1: Backfill Script Running
**What to capture:**
```bash
python scripts/backfill_embeddings.py
```
**Show:**
- Terminal output with progress
- Number of datasets embedded
- Success message

#### Screenshot 2: Verification Script
**What to capture:**
```bash
python scripts/verify_m3_setup.py
```
**Show:**
- All green checkmarks ✅
- "ALL CHECKS PASSED"

#### Screenshot 3: API Response (Semantic Mode)
**What to capture:**
```bash
curl "http://localhost:8000/api/v1/search/hybrid?q=customer&mode=semantic"
```
**Show:**
- Status: 200 OK
- `"mode": "semantic"` in response
- Results with datasets

#### Screenshot 4: API Response (Keyword Mode - Comparison)
**What to capture:**
```bash
curl "http://localhost:8000/api/v1/search/hybrid?q=customer&mode=keyword"
```
**Show:**
- Different results than semantic mode
- `"mode": "keyword"` in response

---

### **Demo 2: Frontend - Search UI**

#### Screenshot 5: Search UI - Dropdown
**What to capture:**
- Browser at search page
- Dropdown showing all 3 modes:
  - Keyword
  - Semantic
  - Hybrid

#### Screenshot 6: Search Results - Keyword Mode
**What to capture:**
- Search for "customer" or "data"
- Mode: Keyword
- Results showing
- **"Why matched"** label showing "keyword match"

#### Screenshot 7: Search Results - Semantic Mode
**What to capture:**
- Same search term
- Mode: Semantic
- Different results
- **"Why matched"** label showing "semantic similarity: XX%"

#### Screenshot 8: Search Results - Hybrid Mode
**What to capture:**
- Same search term
- Mode: Hybrid
- Mixed results
- **"Why matched"** labels showing both types

#### Screenshot 9: Fallback Message (Before Backfill)
**What to capture:**
- Semantic mode selected but not ready
- Error message: "Semantic search requires embedding generation"
- Honest fallback copy

---

### **Bonus: Code Screenshots**

#### Screenshot 10: GitHub Commits
**What to capture:**
- GitHub repo showing your commits:
  - `39e86fc` - Enhanced backfill
  - `b894644` - Auto re-embedding service
  - `34cd8ed` - Search UI
  - `70b86c7` - Helper scripts

#### Screenshot 11: Migration File
**What to capture:**
- `backend/migrations/0021_m3_embedding_diagnostics.sql`
- Show table creation

#### Screenshot 12: Service Code
**What to capture:**
- `backend/app/services/embedding_service.py`
- Key functions visible

---

## 📋 Screenshot Taking Order

**After getting DATABASE_URL:**

1. ✅ Take Screenshot 9 first (fallback message - before backfill)
2. Run `python scripts/apply_migration_0021.py`
3. Run `python scripts/backfill_embeddings.py`
   - ✅ Take Screenshot 1 (while running)
4. Run `python scripts/verify_m3_setup.py`
   - ✅ Take Screenshot 2
5. Test API endpoints
   - ✅ Take Screenshots 3 & 4
6. Open browser
   - ✅ Take Screenshots 5, 6, 7, 8
7. GitHub
   - ✅ Take Screenshots 10, 11, 12

---

## 🎯 Minimum Required for Demo

**Must Have (5 screenshots):**
1. Backfill running (Screenshot 1)
2. API returning 200 for semantic (Screenshot 3)
3. UI with dropdown (Screenshot 5)
4. Search results with "why matched" (Screenshot 7)
5. GitHub commits (Screenshot 10)

**Nice to Have:**
- All 12 screenshots

---

## 💾 Where to Save

Create folder: `d:\team-repo\demo-screenshots\`

Name files:
- `01-backfill-running.png`
- `02-verification-pass.png`
- `03-api-semantic-200.png`
- `04-api-keyword-comparison.png`
- `05-ui-dropdown.png`
- `06-results-keyword.png`
- `07-results-semantic.png`
- `08-results-hybrid.png`
- `09-fallback-message.png`
- `10-github-commits.png`
- `11-migration-code.png`
- `12-service-code.png`

---

**Note:** Some screenshots can only be taken after M2 provides DATABASE_URL!
