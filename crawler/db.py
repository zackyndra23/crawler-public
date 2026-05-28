from __future__ import annotations

from pymongo import MongoClient
from .config import cfg

_client: MongoClient | None = None

def get_client() -> MongoClient:
    global _client
    if _client is None:
        _client = MongoClient(cfg.MONGO_URI)
    return _client

def get_db():
    return get_client()[cfg.MONGO_DB]

def jobs_coll():
    return get_db()[cfg.JOBS_COLL]

def data_coll():
    return get_db()[cfg.DATA_COLL]

def logs_coll():
    return get_db()[cfg.LOGS_COLL]