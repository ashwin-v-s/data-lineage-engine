#!/usr/bin/env python3
"""Quick test to verify Gemini API is working"""
import os
from dotenv import load_dotenv

load_dotenv()

import google.generativeai as genai

api_key = os.getenv("GEMINI_API_KEY")
print(f"🔑 API Key found: {api_key[:20]}...")

genai.configure(api_key=api_key)

result = genai.embed_content(
    model="models/embedding-001",
    content="test semantic search dataset",
    task_type="retrieval_document"
)

embedding = result['embedding']
print(f"✅ Gemini embeddings working!")
print(f"📊 Dimension: {len(embedding)}")
print(f"🔢 First 5 values: {embedding[:5]}")
print(f"\n💰 Cost: $0.00 (FREE!)")
print(f"🎯 Ready to backfill {194} datasets!")
