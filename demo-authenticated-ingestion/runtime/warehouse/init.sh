#!/bin/bash
set -euo pipefail

psql --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" \
  --set=dbt_password="$POSTGRES_PASSWORD" \
  --set=ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE dbt_demo LOGIN PASSWORD :'dbt_password';
CREATE SCHEMA raw_enterprise AUTHORIZATION dbt_demo;
CREATE SCHEMA staging AUTHORIZATION dbt_demo;
CREATE SCHEMA analytics AUTHORIZATION dbt_demo;

SET ROLE dbt_demo;

CREATE TABLE raw_enterprise.demo_run_batches (
    batch_id UUID PRIMARY KEY,
    airflow_run_id TEXT NOT NULL UNIQUE,
    captured_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_name TEXT NOT NULL DEFAULT 'kairos_authenticated_demo'
);

CREATE TABLE raw_enterprise.customers (
    customer_id INTEGER PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    signup_date DATE NOT NULL,
    region TEXT NOT NULL
);

CREATE TABLE raw_enterprise.orders_feed (
    order_id INTEGER PRIMARY KEY,
    customer_id INTEGER NOT NULL REFERENCES raw_enterprise.customers(customer_id),
    order_date DATE NOT NULL,
    order_total NUMERIC(12, 2) NOT NULL,
    order_status TEXT NOT NULL,
    ingestion_batch_id UUID REFERENCES raw_enterprise.demo_run_batches(batch_id),
    UNIQUE (ingestion_batch_id)
);
CREATE SEQUENCE raw_enterprise.orders_feed_order_id_seq START WITH 6001;
ALTER TABLE raw_enterprise.orders_feed ALTER COLUMN order_id
    SET DEFAULT nextval('raw_enterprise.orders_feed_order_id_seq');

CREATE TABLE raw_enterprise.payments_feed (
    payment_id INTEGER PRIMARY KEY,
    order_id INTEGER NOT NULL REFERENCES raw_enterprise.orders_feed(order_id),
    payment_status TEXT NOT NULL,
    settled_at TIMESTAMPTZ,
    ingestion_batch_id UUID REFERENCES raw_enterprise.demo_run_batches(batch_id),
    UNIQUE (ingestion_batch_id)
);
CREATE SEQUENCE raw_enterprise.payments_feed_payment_id_seq START WITH 9007;
ALTER TABLE raw_enterprise.payments_feed ALTER COLUMN payment_id
    SET DEFAULT nextval('raw_enterprise.payments_feed_payment_id_seq');

INSERT INTO raw_enterprise.customers VALUES
    (101, 'Alex Example', 'alex@example.invalid', '2024-01-10', 'North'),
    (102, 'Blair Sample', 'blair@example.invalid', '2024-02-14', 'South'),
    (103, 'Casey Demo', 'casey@example.invalid', '2024-03-02', 'North'),
    (104, 'Drew Example', 'drew@example.invalid', '2024-03-18', 'West'),
    (105, 'Elliot Sample', 'elliot@example.invalid', '2024-04-05', 'South');

INSERT INTO raw_enterprise.orders_feed VALUES
    (5001, 101, '2024-04-01', 125.00, 'complete'),
    (5002, 102, '2024-04-01', 80.00, 'complete'),
    (5003, 103, '2024-04-02', 240.00, 'complete'),
    (5004, 101, '2024-04-02', 60.00, 'complete'),
    (5005, 104, '2024-04-03', 95.00, 'complete'),
    (5006, 105, '2024-04-03', 400.00, 'complete');

INSERT INTO raw_enterprise.payments_feed VALUES
    (9001, 5001, 'settled', '2024-04-01 10:05:00+00'),
    (9002, 5002, 'settled', '2024-04-01 11:10:00+00'),
    (9003, 5003, 'settled', '2024-04-02 08:40:00+00'),
    (9004, 5004, 'settled', '2024-04-02 15:15:00+00'),
    (9005, 5005, 'settled', '2024-04-03 09:25:00+00'),
    (9006, 5006, 'pending', NULL);

SELECT setval('raw_enterprise.orders_feed_order_id_seq',
    GREATEST((SELECT COALESCE(MAX(order_id), 6000) + 1 FROM raw_enterprise.orders_feed), 6001), false);
SELECT setval('raw_enterprise.payments_feed_payment_id_seq',
    GREATEST((SELECT COALESCE(MAX(payment_id), 9006) + 1 FROM raw_enterprise.payments_feed), 9007), false);

RESET ROLE;
SQL
