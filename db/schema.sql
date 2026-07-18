CREATE TABLE IF NOT EXISTS crawl_jobs (
    id TEXT PRIMARY KEY,
    seed_url TEXT NOT NULL,
    status TEXT NOT NULL,
    max_pages INTEGER NOT NULL,
    stopped_reason TEXT,
    stats TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS crawled_pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    url TEXT NOT NULL,
    final_url TEXT NOT NULL,
    title TEXT NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    text_preview TEXT NOT NULL DEFAULT '',
    text_length INTEGER NOT NULL,
    priority_score INTEGER NOT NULL DEFAULT 0,
    depth INTEGER NOT NULL,
    status_code INTEGER NOT NULL,
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES crawl_jobs(id)
);

CREATE INDEX IF NOT EXISTS idx_crawled_pages_job_id ON crawled_pages(job_id);

CREATE TABLE IF NOT EXISTS icp_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_key TEXT NOT NULL DEFAULT '',
    offering TEXT NOT NULL,
    target_industries TEXT NOT NULL DEFAULT '[]',
    target_company_size TEXT NOT NULL DEFAULT '',
    target_personas TEXT NOT NULL DEFAULT '[]',
    pain_points_solved TEXT NOT NULL DEFAULT '[]',
    disqualifiers TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS analysis_jobs (
    id TEXT PRIMARY KEY,
    crawl_job_id TEXT NOT NULL,
    status TEXT NOT NULL,
    report TEXT,
    error_message TEXT,
    model TEXT,
    page_count INTEGER,
    icp_profile_id TEXT,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (crawl_job_id) REFERENCES crawl_jobs(id),
    FOREIGN KEY (icp_profile_id) REFERENCES icp_profiles(id)
);

CREATE INDEX IF NOT EXISTS idx_analysis_jobs_crawl_job_id ON analysis_jobs(crawl_job_id);

CREATE TABLE IF NOT EXISTS prospecting_jobs (
    id TEXT PRIMARY KEY,
    seed_url TEXT NOT NULL,
    domain TEXT NOT NULL,
    status TEXT NOT NULL,
    report TEXT,
    error_message TEXT,
    model TEXT,
    icp_profile_id TEXT NOT NULL,
    people_count INTEGER,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    FOREIGN KEY (icp_profile_id) REFERENCES icp_profiles(id)
);

CREATE INDEX IF NOT EXISTS idx_prospecting_jobs_icp_profile_id ON prospecting_jobs(icp_profile_id);
