# M3 Status Report for M4 (@gaureehatkar)

**Date:** December 2024  
**Author:** M3 (@ashwin-v-s)  
**Requesting Team Member:** M4 (@gaureehatkar)

---

## 📊 Summary Status

| Item | Status | Notes |
|------|--------|-------|
| **Embedding backfill** | ⚠️ CODE ONLY | Script enhanced but NOT executed |
| **Semantic search** | ⚠️ CODE ONLY | Returns 503 until embeddings exist |
| **Auto re-embedding** | ✅ CODE COMPLETE | Hooks into metadata edits |
| **Search UI** | ✅ CODE COMPLETE | 3-mode selector + match reasons |
| **Migration 0021** | ⚠️ NOT APPLIED | SQL file exists, needs DB execution |
| **Migration 0022** | ❌ DOES NOT EXIST | No 0022 migration in repo |
| **OpenLineage API** | ✅ EXISTS | Lineage API working (pre-M3) |
| **Owner → UUID mapping** | ❌ NOT IMPLEMENTED | No mapping service exists |

---

## 1. Embedding Backfill Status ⚠️

**What exists:**
- ✅ Enhanced script: `scripts/backfill_embeddings.py`
- ✅ `.env.example` has `OPENAI_API_KEY` placeholder
- ✅ Migration 0012 added pgvector column (pre-existing)

**What is MISSING:**
- ❌ Backfill script has **NOT been executed**
- ❌ No `OPENAI_API_KEY` in production `.env`
- ❌ Zero embeddings in database (all NULL)
- ❌ Semantic search returns **503** "no dataset has been embedded yet"

**Impact on M4:**
- Semantic search is not functional yet
- Search UI works but only in keyword mode

**To complete:**
```bash
# M3 needs to do this:
cd d:\team-repo
echo "OPENAI_API_KEY=sk-..." >> .env
python scripts/backfill_embeddings.py --dry-run
python scripts/backfill_embeddings.py
```

---

## 2. Automatic Re-Embedding ✅

**Status:** CODE COMPLETE (commit b894644)

**What exists:**
- ✅ `backend/app/services/embedding_service.py`
  - `auto_reembed_dataset()` function
  - `generate_embedding()` with OpenAI API
  - `record_embedding_diagnostic()` for failure tracking
- ✅ Hooked into `backend/app/api/routes/metadata.py`
  - Triggers on description updates (line ~108)
- ✅ Migration 0021 SQL file created

**What is MISSING:**
- ❌ Migration 0021 **NOT applied to production**
- ❌ `embedding_diagnostics` table does not exist yet
- ❌ `dataset.embedding_updated_at` column not added yet

**Impact on M4:**
- Code works but diagnostics table missing
- Failed embeds won't record (will log only)

**To complete:**
```sql
-- Apply migration 0021
psql $DATABASE_URL -f backend/migrations/0021_m3_embedding_diagnostics.sql
```

---

## 3. Search UI ✅

**Status:** CODE COMPLETE (commit 34cd8ed)

**What exists:**
- ✅ `frontend/src/components/SearchBar.jsx`
  - Keyword/semantic/hybrid dropdown
  - Auto-detects semantic availability (checks for 503)
  - "Why matched" labels with percentages
  - Honest fallback when semantic unavailable
- ✅ `frontend/src/components/SearchBar.css` - Full styling
- ✅ `frontend/src/views/search.jsx` - Search page

**What works NOW:**
- Keyword mode works immediately
- UI gracefully falls back when semantic not ready
- Shows "semantic (not ready)" in dropdown

**What needs backend:**
- Semantic/hybrid modes need embeddings (item #1)

---

## 4. Migration 0022 ❌

**Status:** DOES NOT EXIST

**Finding:**
- No migration file `0022_*.sql` in repo
- Last migration is `0020_stewardship_grants.sql` (pre-M3)
- M3's only migration is `0021_m3_embedding_diagnostics.sql`

**Impact on M4:**
- If you're depending on 0022, it doesn't exist
- Check with other team members (M2/M4 might own it)

---

## 5. OpenLineage Ingestion & Lineage API ✅

**Status:** EXISTS & WORKING (pre-M3 work)

**What exists:**
- ✅ `backend/app/api/routes/lineage.py`
  - `GET /api/v1/assets/{asset_id}/lineage`
  - Query params: `as_of`, `recorded_as_of`, `depth`, `granularity`
  - `GET /lineage/edges/{edge_id}/evidence`
- ✅ Lineage tables exist (pre-existing migrations)
  - `lineage_edge`
  - `evidence`
  - `edge_temporal_version`
  - `execution_state`
- ✅ Evidence strength calculation service

**M4 can safely use:**
```python
# Get downstream impact
GET /api/v1/assets/{dataset_id}/lineage?depth=3

# Get edge evidence
GET /lineage/edges/{edge_id}/evidence
```

**NOT part of M3 scope** - this was already built.

---

## 6. Dataset Owner → Workspace Member UUID Mapping ❌

**Status:** NOT IMPLEMENTED

**What was checked:**
- ❌ No `owner_mapping` service
- ❌ No `dataset.owner` → `workspace_member.user_id` resolver
- ❌ No API endpoint for owner resolution

**Current state:**
- `dataset.owner` is a string (e.g., "Data Team", "John Doe")
- `dataset.owner_name` is also a string
- No link to `workspace_member.user_id` UUID

**Impact on M4:**
- **Cannot route incidents to dataset owners automatically**
- **Cannot send notifications to owners**
- **Cannot check owner permissions**

**What M4 needs:**
Either:
1. **Option A:** M4 implements a string-match resolver:
   ```python
   # Match dataset.owner_name to workspace_member.full_name
   # Fuzzy match or exact match
   ```

2. **Option B:** M1/M2 creates owner identity service:
   ```python
   # backend/app/services/owner_resolution.py
   def resolve_owner_to_user_id(dataset_id: str) -> Optional[str]:
       # Match owner string to workspace member UUID
   ```

3. **Option C:** Store UUID at ingestion time:
   ```sql
   ALTER TABLE dataset ADD COLUMN owner_user_id UUID REFERENCES workspace_member(user_id);
   ```

**Recommendation:** M4 should ask team lead who owns this. It's not in M3 scope.

---

## 7. What M4 Can Use RIGHT NOW

### ✅ Ready to use:
1. **Lineage API** - Works fully
   - Upstream/downstream queries
   - Edge evidence retrieval
   - Temporal queries (as_of, recorded_as_of)

2. **Keyword search** - Works fully
   - `GET /api/v1/search/hybrid?q=...&mode=keyword`

3. **Metadata API** - Works fully
   - `GET /api/v1/assets/{id}`
   - Asset properties: name, description, owner (string)

4. **Auto re-embedding service** - Code works
   - Just needs migration 0021 applied
   - Then it auto-updates embeddings on metadata edits

### ⚠️ Needs M3 to complete:
1. **Semantic search** - Needs embedding backfill
2. **Embedding diagnostics** - Needs migration 0021 applied

### ❌ Not in M3 scope:
1. **Owner UUID mapping** - Needs team decision on ownership
2. **Migration 0022** - Doesn't exist (check M2/M4)

---

## 8. M3 Action Items

**Priority 1 (blocks M4):**
- [ ] Execute embedding backfill script
- [ ] Apply migration 0021 to production

**Priority 2 (nice to have):**
- [ ] Verify semantic search returns 200
- [ ] Add E2E test for auto re-embedding

**Not M3 responsibility:**
- Owner UUID mapping (needs team decision)
- Migration 0022 (doesn't exist)

---

## 9. M4 Workarounds

**For incident routing without owner UUIDs:**

**Option 1: String match (immediate)**
```python
# In M4's incident service
def find_owner_user_id(dataset_id: str) -> Optional[str]:
    cur.execute("""
        SELECT wm.user_id 
        FROM dataset d
        JOIN workspace_member wm 
          ON LOWER(TRIM(d.owner_name)) = LOWER(TRIM(wm.full_name))
        WHERE d.id = %s AND wm.status = 'ACTIVE'
        LIMIT 1
    """, (dataset_id,))
    result = cur.fetchone()
    return result[0] if result else None
```

**Option 2: Team-based routing**
```python
# Route to team instead of individual
def route_incident_to_team(dataset_id: str):
    cur.execute("SELECT owner FROM dataset WHERE id = %s", (dataset_id,))
    team_name = cur.fetchone()[0]
    # Send to all members with matching team
    cur.execute("""
        SELECT user_id FROM workspace_member 
        WHERE metadata->>'team' = %s AND status = 'ACTIVE'
    """, (team_name,))
```

**Option 3: Fallback to workspace admins**
```python
# If owner not found, route to admins
def route_incident_fallback(workspace_id: str):
    cur.execute("""
        SELECT user_id FROM workspace_member 
        WHERE workspace_id = %s AND role IN ('owner', 'admin')
    """, (workspace_id,))
```

---

## 10. Contact & Questions

**M3 commits:**
- `39e86fc` - Enhanced backfill script
- `b894644` - Auto re-embedding service
- `34cd8ed` - Search UI
- `1f93cfb` - Updated TODO

**For questions:**
- Lineage API: Check pre-existing work (not M3)
- Owner mapping: Ask team lead (not in any member's scope)
- Migration 0022: Check M2 or M4 (not M3)

**What M3 will do next:**
1. Run embedding backfill
2. Apply migration 0021
3. Verify semantic search works

---

**TL;DR for M4:**
- ✅ **Lineage API works** - use it now
- ✅ **Keyword search works** - use it now  
- ⚠️ **Semantic search** - M3 needs to run backfill first
- ❌ **Owner UUID mapping** - doesn't exist, M4 needs workaround
- ⚠️ **Migration 0021** - exists but not applied yet

Let me know what else you need!
