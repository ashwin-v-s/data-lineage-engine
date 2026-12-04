#!/usr/bin/env python3
"""Test new Google Genai library with AQ token"""
import os
from dotenv import load_dotenv

load_dotenv()

from google import genai
from google.genai import types

api_key = os.getenv("GEMINI_API_KEY")
print(f"🔑 API Key found: {api_key[:20]}...")

client = genai.Client(api_key=api_key)

# Test embedding generation
response = client.models.embed_content(
    model='models/text-embedding-004',
    contents='test semantic search dataset'
)

embedding = response.embeddings[0].values
print(f"✅ Gemini embeddings working!")
print(f"📊 Dimension: {len(embedding)}")
print(f"🔢 First 5 values: {embedding[:5]}")
print(f"\n💰 Cost: $0.00 (FREE!)")
print(f"🎯 Ready to backfill {194} datasets!")
