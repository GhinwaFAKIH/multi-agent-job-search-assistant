"""Existing Supabase jobs table; no schema migration required."""
import os
from functools import lru_cache
from config import ROOT

@lru_cache(maxsize=1)
def client():
    from supabase import create_client
    return create_client(os.environ["SUPABASE_URL"],
                         os.environ["SUPABASE_SERVICE_ROLE_KEY"])

def get_job(url):
    response = client().table("jobs").select("*").eq("url", url).limit(1).execute()
    return response.data[0] if response.data else None

def job_exists(url):
    return get_job(url) is not None

def save_job(job):
    return client().table("jobs").upsert(
        job, on_conflict="url", ignore_duplicates=True
    ).execute().data

def update_job(url, **fields):
    return client().table("jobs").update(fields).eq("url", url).execute().data

def get_jobs():
    return client().table("jobs").select("*").limit(1000).execute().data
