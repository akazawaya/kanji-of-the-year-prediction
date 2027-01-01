PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS news_articles (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    published_on DATE NOT NULL,
    article_url TEXT NOT NULL UNIQUE,
    is_result_article BOOLEAN NOT NULL CHECK (is_result_article IN (0, 1)),
    article_category_code INTEGER,
    article_category TEXT,
    main_category TEXT,
    collected_at TIMESTAMP NOT NULL
);
CREATE INDEX IF NOT EXISTS news_published ON news_articles(published_on);

CREATE TABLE IF NOT EXISTS kanji_characters (
    id INTEGER PRIMARY KEY,
    kanji TEXT NOT NULL UNIQUE CHECK (length(kanji) = 1),
    jis_level INTEGER NOT NULL CHECK (jis_level BETWEEN 0 AND 4),
    is_joyo_kanji BOOLEAN NOT NULL CHECK (is_joyo_kanji IN (0, 1)),
    is_kyoiku_kanji BOOLEAN NOT NULL CHECK (is_kyoiku_kanji IN (0, 1)),
    kanken_grade TEXT,
    stroke_count INTEGER NOT NULL CHECK (stroke_count > 0),
    classified_on DATE NOT NULL,
    dictionary_url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kanji_meanings (
    id INTEGER PRIMARY KEY,
    kanji_character_id INTEGER NOT NULL REFERENCES kanji_characters(id),
    sense_no INTEGER NOT NULL CHECK (sense_no > 0),
    meaning TEXT NOT NULL,
    UNIQUE (kanji_character_id, sense_no)
);
CREATE TABLE IF NOT EXISTS kanji_readings (
    id INTEGER PRIMARY KEY,
    kanji_character_id INTEGER NOT NULL REFERENCES kanji_characters(id),
    reading_type TEXT NOT NULL CHECK (reading_type IN ('音読み','訓読み')),
    reading TEXT NOT NULL,
    UNIQUE (kanji_character_id, reading_type, reading)
);
CREATE TABLE IF NOT EXISTS kanji_words (
    id INTEGER PRIMARY KEY,
    kanji_character_id INTEGER NOT NULL REFERENCES kanji_characters(id),
    usage_type TEXT NOT NULL CHECK (usage_type IN ('下つき','先頭')),
    word TEXT NOT NULL,
    UNIQUE (kanji_character_id, usage_type, word)
);
CREATE TABLE IF NOT EXISTS voting_events (
    id INTEGER PRIMARY KEY,
    year INTEGER NOT NULL UNIQUE,
    closed_on DATE NOT NULL,
    announced_on DATE NOT NULL CHECK (announced_on >= closed_on),
    total_vote_count INTEGER NOT NULL CHECK (total_vote_count > 0),
    source_url TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kanji_results (
    id INTEGER PRIMARY KEY,
    voting_event_id INTEGER NOT NULL REFERENCES voting_events(id),
    kanji_character_id INTEGER NOT NULL REFERENCES kanji_characters(id),
    rank INTEGER NOT NULL CHECK (rank > 0),
    vote_count INTEGER NOT NULL CHECK (vote_count > 0),
    UNIQUE (voting_event_id, kanji_character_id)
);

CREATE VIEW IF NOT EXISTS prediction_news AS
SELECT v.year, n.published_on, n.title, n.article_url
FROM voting_events v JOIN news_articles n
  ON n.published_on >= printf('%04d-01-01', v.year)
 AND n.published_on < v.announced_on
WHERE n.is_result_article = 0;

CREATE VIEW IF NOT EXISTS evaluation_results AS
SELECT v.year, r.rank, k.kanji, r.vote_count, 100.0 * r.vote_count / v.total_vote_count AS vote_pct
FROM kanji_results r
JOIN voting_events v ON v.id = r.voting_event_id
JOIN kanji_characters k ON k.id = r.kanji_character_id;
