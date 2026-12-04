#!/usr/bin/env python3
"""Test FREE Hugging Face embeddings (runs locally!)"""

print("Loading model (first time will download ~400MB)...")

from sentence_transformers import SentenceTransformer

# Use a small, fast model
model = SentenceTransformer('all-MiniLM-L6-v2')

# Test embedding generation
text = "test semantic search dataset"
embedding = model.encode(text)

print(f"✅ Hugging Face embeddings working!")
print(f"📊 Dimension: {len(embedding)}")
print(f"🔢 First 5 values: {embedding[:5]}")
print(f"\n💰 Cost: $0.00 (Completely FREE!)")
print(f"🏠 Runs locally - no API key needed!")
print(f"🎯 Ready to backfill {194} datasets!")
