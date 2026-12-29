// Power Query (M). Create a text parameter named DataFolder that holds the full path of
// data\processed\powerbi, ending with a backslash. Then add each query below as a blank query with
// the name in its comment. Culture "en-GB" reads the dates and decimals the same on every computer.

// dim_date
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_date.csv"), [Delimiter = ",", Encoding = 65001]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {{"date", type date}, {"year", Int64.Type}, {"month_number", Int64.Type}, {"month", type text}, {"month_key", Int64.Type}, {"month_start", type date}, {"is_complete_month", type text}}, "en-GB"),
    Flag = Table.TransformColumns(Typed, {{"is_complete_month", each _ = "t", type logical}})
in
    Flag

// dim_product
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_product.csv"), [Delimiter = ",", Encoding = 65001, QuoteStyle = QuoteStyle.Csv]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {{"stock_code", type text}, {"description", type text}, {"inferred_type", type text}})
in
    Typed

// dim_country
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_country.csv"), [Delimiter = ",", Encoding = 65001]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {{"country", type text}})
in
    Typed

// dim_customer
let
    Source = Csv.Document(File.Contents(DataFolder & "dim_customer.csv"), [Delimiter = ",", Encoding = 65001]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Blanks = Table.ReplaceValue(Headers, "", null, Replacer.ReplaceValue, Table.ColumnNames(Headers)),
    Typed = Table.TransformColumnTypes(Blanks, {{"customer_id", type text}, {"segment", type text}, {"recency_days", Int64.Type}, {"frequency", Int64.Type}, {"monetary", Currency.Type}, {"r_score", Int64.Type}, {"f_score", Int64.Type}, {"m_score", Int64.Type}, {"first_order_date", type date}, {"last_order_date", type date}, {"cohort_month", type date}, {"churn_probability", type number}, {"is_flagged", type logical}}, "en-GB")
in
    Typed

// fact_sales
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_sales.csv"), [Delimiter = ",", Encoding = 65001]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {{"date", type date}, {"invoice_no", type text}, {"customer_id", type text}, {"country", type text}, {"stock_code", type text}, {"value_component", type text}, {"quantity", Int64.Type}, {"amount", Currency.Type}}, "en-GB")
in
    Typed

// fact_cohort
let
    Source = Csv.Document(File.Contents(DataFolder & "fact_cohort.csv"), [Delimiter = ",", Encoding = 65001]),
    Headers = Table.PromoteHeaders(Source, [PromoteAllScalars = true]),
    Typed = Table.TransformColumnTypes(Headers, {{"cohort_month", type date}, {"month_number", Int64.Type}, {"cohort_size", Int64.Type}, {"active_customers", Int64.Type}}, "en-GB")
in
    Typed
