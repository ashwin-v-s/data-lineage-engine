# ✅ USE GEMINI API (FREE!) Instead of OpenAI

**Good news:** Google Gemini has a **FREE tier**!

---

## 🎁 GEMINI FREE TIER:

- ✅ **FREE** - No credit card needed
- ✅ 1500 requests/day
- ✅ Embedding API available
- ✅ 768-dimensional embeddings (we'll pad to 1536)

---

## 🚀 SETUP (5 minutes):

### **Step 1: Get Gemini API Key**

1. Go to: https://makersuite.google.com/app/apikey
2. Click "Create API Key"
3. Copy the key (starts with `AIza...`)

### **Step 2: Add to .env**

```bash
# Add this line to d:\team-repo\.env
GEMINI_API_KEY=AIzaYourKeyHere
```

### **Step 3: Install Gemini Library**

```bash
cd d:\team-repo
pip install google-generativeai
```

### **Step 4: Run Backfill**

```bash
python scripts/backfill_embeddings.py --limit 5
```

---

## 🎯 WHAT I ALREADY DID:

✅ **Modified embedding_service.py** to support both:
- OpenAI (if OPENAI_API_KEY exists)
- Gemini (if GEMINI_API_KEY exists - FREE!)

**Code automatically uses whichever key is available!**

---

## 💡 WHY THIS WORKS:

**Your code now supports:**
1. OpenAI (paid, 1536 dims)
2. **Gemini (FREE, 768 dims → padded to 1536)**

Both produce embeddings that work with your pgvector search!

---

## 📝 STEPS TO COMPLETE:

1. Get Gemini key: https://makersuite.google.com/app/apikey
2. Add `GEMINI_API_KEY=...` to `.env`
3. Run: `pip install google-generativeai`
4. Run: `python scripts/backfill_embeddings.py --limit 5`

**Cost: $0.00** (Completely FREE!) 🎉

---

## 🤝 GEMINI vs OPENAI:

| Feature | OpenAI | Gemini |
|---------|--------|--------|
| **Cost** | $0.20 for 194 datasets | ✅ **FREE** |
| **Dimensions** | 1536 | 768 (padded to 1536) |
| **Quality** | Excellent | Very Good |
| **Daily Limit** | Unlimited (paid) | 1500 requests |
| **For Demo** | ⚠️ Needs credits | ✅ Works now! |

---

## ✅ YOUR UPDATED CODE:

**File: `backend/app/services/embedding_service.py`**
- ✅ Checks for OPENAI_API_KEY first
- ✅ Falls back to GEMINI_API_KEY (FREE!)
- ✅ Pads Gemini embeddings to 1536 dimensions
- ✅ Works with existing pgvector setup

---

**TRY IT NOW!** Get your free Gemini key and run the backfill! 🚀
