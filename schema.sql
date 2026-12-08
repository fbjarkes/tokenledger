CREATE TABLE IF NOT EXISTS daily (
  host                TEXT NOT NULL,
  period              TEXT NOT NULL,     -- "2026-11-15"
  agent               TEXT NOT NULL,     -- "all"
  inputTokens         INTEGER,
  outputTokens        INTEGER,
  cacheCreationTokens INTEGER,
  cacheReadTokens     INTEGER,
  totalTokens         INTEGER,
  totalCost           REAL,
  modelsUsed          TEXT,              -- JSON array
  metadata            TEXT,              -- JSON object, e.g. {"agents":["claude"]}
  raw                 TEXT,              -- the original day object, verbatim
  receivedAt          TEXT,              -- UTC ISO-8601, the last time this row was written
  PRIMARY KEY (host, period, agent)
);

CREATE TABLE IF NOT EXISTS modelBreakdown (
  host                  TEXT NOT NULL,
  period                TEXT NOT NULL,
  agent                 TEXT NOT NULL,
  modelName             TEXT NOT NULL,   -- "claude-opus-5-5", "unknown" (Copilot)
  inputTokens           INTEGER,
  outputTokens          INTEGER,
  cacheCreationTokens   INTEGER,
  cacheCreation1hTokens INTEGER,         -- only on Claude rows
  cacheReadTokens       INTEGER,
  cost                  REAL,
  storedCost            REAL,            -- only on Copilot rows
  PRIMARY KEY (host, period, agent, modelName)
);
