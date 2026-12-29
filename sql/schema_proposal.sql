-- PROPOSAL for review: PostgreSQL schema for Online Retail II.
-- staging keeps every source row unchanged. core holds the unique records, so rows classed as
-- sheet_overlap exist in staging only (see staging.unloaded_line).

BEGIN;

CREATE SCHEMA staging;
CREATE SCHEMA core;

CREATE TABLE staging.source_file (
    source_file_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_name      text        NOT NULL,
    source_url     text        NOT NULL,
    sha256         char(64)    NOT NULL UNIQUE,
    loaded_at      timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE staging.transaction_line (
    source_file_id integer   NOT NULL REFERENCES staging.source_file,
    source_sheet   text      NOT NULL,
    source_row     integer   NOT NULL CHECK (source_row >= 2),
    invoice        text      NOT NULL,
    stock_code     text      NOT NULL,
    description    text,
    quantity       integer   NOT NULL,
    invoice_date   timestamp NOT NULL,  -- the source gives no time zone
    price          numeric(12, 3) NOT NULL,
    customer_id    text,
    country        text      NOT NULL,
    PRIMARY KEY (source_file_id, source_sheet, source_row)
);

CREATE TABLE core.customer (
    customer_id text PRIMARY KEY CHECK (customer_id ~ '^[0-9]{5}$')
);

CREATE TABLE core.product (
    stock_code     text PRIMARY KEY CHECK (stock_code = upper(btrim(stock_code))),
    description    text,  -- one chosen label; the original text stays on each line
    -- NULL for a product. The types are inferred from descriptions, not provided by UCI.
    non_product_type text CHECK (non_product_type IN (
        'postage', 'fee', 'manual', 'discount', 'sample', 'bad_debt', 'voucher', 'test'
    ))
);

CREATE TABLE core.invoice (
    invoice_no   text PRIMARY KEY CHECK (invoice_no ~ '^[AC]?[0-9]{6}$'),
    invoice_type text GENERATED ALWAYS AS (
        CASE left(invoice_no, 1)
            WHEN 'C' THEN 'cancellation'
            WHEN 'A' THEN 'accounting_adjustment'
            ELSE 'sale'
        END
    ) STORED,
    customer_id  text REFERENCES core.customer,  -- NULL when the source has no customer
    country      text      NOT NULL,  -- kept here because some customers have several
    invoiced_at  timestamp NOT NULL   -- earliest line timestamp
);

CREATE TABLE core.invoice_line (
    invoice_line_id  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    invoice_no       text    NOT NULL REFERENCES core.invoice,
    stock_code       text    NOT NULL REFERENCES core.product,
    description      text,
    quantity         integer NOT NULL CHECK (quantity <> 0),
    unit_price       numeric(12, 3) NOT NULL,
    line_total       numeric(16, 3) GENERATED ALWAYS AS (quantity * unit_price) STORED,
    line_at          timestamp NOT NULL,
    record_class     text    NOT NULL CHECK (record_class IN (
        'accounting_adjustment', 'cancellation', 'non_product', 'non_positive_quantity',
        'non_positive_price', 'anonymous_sale', 'customer_sale'
    )),
    -- The split between cancellation and return is inferred from timing.
    value_component  text    NOT NULL CHECK (value_component IN (
        'accounting_adjustment', 'non_product_charge', 'product_cancellation', 'product_return',
        'product_reversal_unlinked', 'no_value', 'gross_product_sale'
    )),
    is_repeated_line boolean NOT NULL,  -- kept in sales; flag only
    source_file_id   integer NOT NULL,
    source_sheet     text    NOT NULL,
    source_row       integer NOT NULL,
    UNIQUE (source_file_id, source_sheet, source_row),
    FOREIGN KEY (source_file_id, source_sheet, source_row) REFERENCES staging.transaction_line,
    CHECK (
        (value_component = 'gross_product_sale')
        = (record_class IN ('anonymous_sale', 'customer_sale'))
    ),
    CHECK (
        record_class NOT IN ('anonymous_sale', 'customer_sale')
        OR (quantity > 0 AND unit_price > 0)
    )
);

CREATE INDEX invoice_customer_time_idx ON core.invoice (customer_id, invoiced_at);
CREATE INDEX invoice_time_idx ON core.invoice (invoiced_at);
CREATE INDEX invoice_line_invoice_idx ON core.invoice_line (invoice_no);
CREATE INDEX invoice_line_product_idx ON core.invoice_line (stock_code);

-- Source rows without a core record. After a full load this is exactly the worksheet overlap.
CREATE VIEW staging.unloaded_line AS
SELECT s.*
FROM staging.transaction_line AS s
WHERE NOT EXISTS (
    SELECT 1
    FROM core.invoice_line AS l
    WHERE (l.source_file_id, l.source_sheet, l.source_row)
        = (s.source_file_id, s.source_sheet, s.source_row)
);

-- One row per order: the input for repeat purchase, RFM, cohort and churn queries.
CREATE VIEW core.customer_order AS
SELECT
    i.invoice_no,
    i.customer_id,
    min(l.line_at)    AS ordered_at,
    sum(l.line_total) AS gross_value
FROM core.invoice AS i
JOIN core.invoice_line AS l USING (invoice_no)
WHERE l.record_class = 'customer_sale'
GROUP BY i.invoice_no, i.customer_id;

-- Product sales, reversals and charges by the month in which each was recorded.
CREATE VIEW core.monthly_sales AS
SELECT
    month,
    gross_product_sales,
    product_cancellations,
    product_returns,
    product_reversals_unlinked,
    gross_product_sales + product_cancellations + product_returns + product_reversals_unlinked
        AS net_product_sales,
    non_product_charges,
    accounting_adjustments
FROM (
    SELECT
        date_trunc('month', line_at)::date AS month,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'gross_product_sale'), 0)
            AS gross_product_sales,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'product_cancellation'), 0)
            AS product_cancellations,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'product_return'), 0)
            AS product_returns,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'product_reversal_unlinked'), 0)
            AS product_reversals_unlinked,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'non_product_charge'), 0)
            AS non_product_charges,
        coalesce(sum(line_total) FILTER (WHERE value_component = 'accounting_adjustment'), 0)
            AS accounting_adjustments
    FROM core.invoice_line
    GROUP BY 1
) AS component;

COMMIT;
