-- Source-of-truth tables for CDC mode. Runs once when the Postgres volume is created.

-- Knowledge base: one row per PDF page / PPTX slide.
CREATE TABLE IF NOT EXISTS document_pages (
    doc_name   text        NOT NULL,
    page       integer     NOT NULL,
    kind       text        NOT NULL DEFAULT 'pdf',   -- pdf | pptx
    content    text        NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (doc_name, page)
);

-- Customers: same columns as the IBM Telco churn data (snake_case). Derived columns (churned,
-- tenure_group) are computed by cdc/customer_consumer.py when it writes the analytics SQLite database.
CREATE TABLE IF NOT EXISTS customers (
    customer_id       text PRIMARY KEY,
    gender            text,
    senior_citizen    integer,
    partner           text,
    dependents        text,
    tenure_months     integer,
    phone_service     text,
    multiple_lines    text,
    internet_service  text,
    online_security   text,
    online_backup     text,
    device_protection text,
    tech_support      text,
    streaming_tv      text,
    streaming_movies  text,
    contract          text,
    paperless_billing text,
    payment_method    text,
    monthly_charges   double precision,   -- double, not numeric: Debezium sends numerics as base64 by default
    total_charges     double precision,
    churn             text NOT NULL DEFAULT 'No',
    updated_at        timestamptz NOT NULL DEFAULT now()
);

-- FULL: update/delete events carry the whole old row (needed to describe what changed and for deletes),
-- and Debezium never sends "__debezium_unavailable_value" placeholders for large TOASTed page text.
ALTER TABLE document_pages REPLICA IDENTITY FULL;
ALTER TABLE customers REPLICA IDENTITY FULL;
