"""Persistent supervisor state in the existing run-history database.

Live projections never replace the immutable completed run/step evidence.
"""
import json
from . import run_history

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaigns (
 id TEXT PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, root TEXT NOT NULL,
 status TEXT NOT NULL, created REAL NOT NULL, started REAL, finished REAL,
 preview TEXT NOT NULL, command TEXT, owner TEXT, result TEXT,
 recording_error TEXT, report TEXT, hold INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS campaign_jobs (
 campaign_id TEXT NOT NULL REFERENCES campaigns(id), id TEXT NOT NULL,
 status TEXT NOT NULL, started REAL, finished REAL, outcome TEXT,
 PRIMARY KEY(campaign_id,id)
);
CREATE TABLE IF NOT EXISTS campaign_resolutions (
 campaign_id TEXT NOT NULL REFERENCES campaigns(id), resolved REAL NOT NULL,
 audit TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS campaign_daily (
 day TEXT NOT NULL, preview_sha256 TEXT NOT NULL, result TEXT NOT NULL,
 count INTEGER NOT NULL, total REAL NOT NULL, minimum REAL NOT NULL,
 maximum REAL NOT NULL, PRIMARY KEY(day,preview_sha256,result)
);
CREATE TABLE IF NOT EXISTS external_run_resolutions (
 run_id TEXT PRIMARY KEY, original_sha256 TEXT NOT NULL,
 resolved REAL NOT NULL, audit TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS physical_resource_claims (
 resource TEXT NOT NULL, campaign_id TEXT NOT NULL, token TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('RESERVED','UNKNOWN','RELEASED')),
 created REAL NOT NULL, released REAL, evidence TEXT,
 PRIMARY KEY(resource,token)
);
CREATE UNIQUE INDEX IF NOT EXISTS physical_resource_exclusive
 ON physical_resource_claims(resource) WHERE state != 'RELEASED';
CREATE TABLE IF NOT EXISTS physical_reservations (
 campaign_id TEXT PRIMARY KEY REFERENCES campaigns(id), token TEXT NOT NULL UNIQUE,
 descriptor TEXT NOT NULL, created REAL NOT NULL
);
"""


class Store(run_history.History):
    def __init__(self, path, *, readonly=False):
        super().__init__(path, readonly=readonly)
        if not readonly:
            with self.db:
                for statement in SCHEMA.split(';'):
                    if statement.strip():
                        self.db.execute(statement)


def decode(row):
    result = dict(row)
    for key in ('preview', 'owner', 'report', 'outcome'):
        if key in result and result[key] is not None:
            result[key] = json.loads(result[key])
    return result
