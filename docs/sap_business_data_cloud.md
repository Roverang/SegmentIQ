# Case study: SegmentIQ and SAP Business Data Cloud

How SegmentIQ could fit into a company that runs SAP and adopts SAP Business Data Cloud (BDC).

**This is a design on paper.** No SAP system, SAP license or Databricks workspace was used, and nothing here was tested
on one. SAP facts come from the public pages under [sources](#sources), read on 1 January 2027. Check them, and the
licensing, with SAP before any real project.

## What exists and what is proposed

| Part | Status |
| --- | --- |
| Pipeline, PostgreSQL model, RFM, retention, churn model, Power BI report | **Implemented** |
| Four data products with contracts, as views and snapshots | **Implemented** in PostgreSQL. See [data products](data_products.md) |
| Notebook with the same products in Spark SQL | **Implemented**. Run on local Apache Spark, not on Databricks |
| S/4HANA, ECC and BW as sources | Proposed |
| Foundation Services, Datasphere, SAP Databricks, SAP Analytics Cloud | Proposed |
| Zero-copy sharing | Proposed. The PostgreSQL views only show the same trade-off inside one database |

## Scenario

A wholesaler sells through S/4HANA, still runs an ECC system for one region, and has years of sales history in BW. It
wants one definition of net sales, returns and customer segments for dashboards and for machine learning.

## Architecture

```mermaid
flowchart LR
    subgraph SRC[Sources - proposed]
        S4[SAP S/4HANA]
        ECC[SAP ECC]
        BW[SAP BW]
    end
    subgraph BDC[SAP Business Data Cloud - proposed]
        FS[Foundation Services<br/>SAP-managed data products]
        DS[SAP Datasphere<br/>customer-managed data products<br/>and semantic models]
        DBX[SAP Databricks<br/>RFM, retention, churn]
        SAC[SAP Analytics Cloud<br/>dashboards and planning]
    end
    subgraph NOW[SegmentIQ - implemented]
        UCI[UCI dataset] --> PG[(PostgreSQL<br/>core model)]
        PG --> DP[Data products<br/>views and snapshots]
        NB[Spark SQL notebook]
        PG --> PBI[Power BI report]
    end
    S4 -->|SAP-managed extraction| FS
    S4 -.->|replication flow, custom data| DS
    ECC -.->|replication through SLT| DS
    BW -.->|Data Product Generator| DS
    FS ==>|share| DS
    FS ==>|share| DBX
    DS <==>|share| DBX
    DS -->|live models| SAC
    DP -.->|definitions and contracts| DS
    NB -.->|logic to port| DBX
    classDef done fill:#d5f0e3,stroke:#1b7f4d,color:#10261b
    classDef plan fill:#eef1f6,stroke:#6b7a90,color:#1c2430,stroke-dasharray:5 4
    class UCI,PG,DP,NB,PBI done
    class S4,ECC,BW,FS,DS,DBX,SAC plan
```

Green boxes with solid borders exist. Dashed boxes are proposed. Thick arrows are zero-copy shares, and thin arrows
between systems move data or definitions.

## Responsibilities

| Component | Role in BDC | Role for SegmentIQ |
| --- | --- | --- |
| S/4HANA | Source. CDS views give business-level access to its tables | Customers, products, billing documents and returns |
| ECC | Older source, without the same ready-made route | Same data for the remaining region, mapped to the same definitions |
| BW | Existing warehouse. Its Data Product Generator publishes BW data as data products | Sales history from before S/4HANA |
| Foundation Services | Run by SAP. Extract and transform source data, and store it as SAP-managed data products in a HANA Cloud data lake. Customers cannot change them | Supplies standard sales and customer data |
| Datasphere | Integration, modeling and governance. Holds customer-managed data products in its own object store | Joins the sources and owns the definitions of net sales and the four products |
| SAP Databricks | Databricks built into BDC, for data engineering and machine learning | Runs RFM, retention and the churn model, and returns the scores |
| SAP Analytics Cloud | Dashboards and planning | Shows the products. Power BI stays the implemented report |

A company that already has its own Databricks account can use BDC Connect instead of SAP Databricks. That is a separate
offering.

## Integration patterns

| Route | Pattern | Reason | To confirm |
| --- | --- | --- | --- |
| S/4HANA standard data | SAP-managed data product | SAP runs extraction and delta loads | Supported editions, and whether the product has the needed fields |
| S/4HANA custom fields | Replication flow from a CDS view to Datasphere | Keeps business meaning. Supports initial and delta loads | Delta support of each view |
| ECC | Replication flow through a standalone SLT server | The SLT inside S/4HANA does not cover ECC | Releases in SAP Note 2890171, network setup |
| BW | Data Product Generator | Reuses modeled history. Full and delta loads | Supported releases. SAP training says that BW must first move to private cloud edition |
| Small reference tables | Remote table in Datasphere | Current data without a copy | Load on the source system |
| BDC and Databricks, both ways | Delta Sharing | Live access without a copy | Connection approval on both sides |

Databricks now calls the protocol OpenSharing in its documentation.

## Data product strategy

1. **Use SAP-managed products first.** Build a customer-managed one only when the standard one lacks something.
2. **Define each measure once.** Net sales belongs in Datasphere. Databricks and dashboards read it from there.
3. **Carry the contracts over.** The keys, types, definitions and rules in
   [`data_product_contracts.json`](../sql/data_product_contracts.json) are the starting point. BDC describes data products
   with CSN for structure and ORD for discovery. This JSON file is neither, so it would have to be converted.
4. **Keep the keys.** To share a table from Databricks back to BDC, it needs a primary key. All four products have one.
5. **Give each product an owner,** a version and a refresh target that its users agree to.

| Product | Likely SAP input | What would change |
| --- | --- | --- |
| `sales_daily` | Billing document headers and items | Currency, company code and tax have to be handled |
| `customer_360` | Business partner or customer master, plus billing | Merge customers across ECC and S/4HANA first. Needs privacy controls |
| `retention_monthly` | Customer orders | Customers from before the data starts could be recognized from BW history |
| `returns_monthly` | Returns and credit memos with their reference documents | **Returns would be recorded facts.** In SegmentIQ they are inferred from timing |

The inputs in this table are design assumptions from general SAP knowledge, not checked against a system.

## Zero-copy or replication

| Question | Zero-copy share | Replication |
| --- | --- | --- |
| Where is the data? | With the provider. Consumers read it there | A second copy at the consumer |
| How fresh is it? | As fresh as the provider's table, which may itself be a copy | As fresh as the last delta or full load |
| What must be run? | Access rights and the connection | Load jobs, monitoring and reconciliation |
| What does it cost? | No second copy, but reads use the network and the consumer's compute | Storage and load processing |
| What if the provider is down? | No access | The last copy still works |
| Who controls it? | Access can be withdrawn in one place | Every copy needs its own controls and deletion |

Zero-copy starts **after** the data is in BDC. Getting it there from S/4HANA, ECC or BW is still extraction, so the first
step always has a delay.

**Recommendation:** share by default. Replicate when a fixed state is needed, such as month-end reporting or a training
set for the churn model, when a source cannot take the load, or when ECC leaves no other choice. Reconcile every
replicated product with its source after each load.

The same trade-off was [measured in PostgreSQL](data_products.md#what-the-source-change-test-showed): the view showed a new
order at once, and the snapshot only after its refresh. That test covers definitions, freshness and reconciliation. It
does not cover Delta Sharing, security between systems, network cost or SAP behavior.

## Possible steps

1. Agree on the definitions of net sales, return and active customer with the business.
2. Check which SAP-managed products cover them, and list the gaps.
3. Connect S/4HANA and rebuild `sales_daily`. Reconcile it with the finance figures.
4. Add ECC and BW history, and match customers across systems.
5. Move the notebook logic to Databricks, retrain the churn model on company data, and share the scores back.
6. Build dashboards on the shared definitions, and retire duplicate reports.

Main risks: unmatched customers between ECC and S/4HANA, missing fields in standard products, license cost, and personal
data in `customer_360`.

## Sources

| Topic | Page |
| --- | --- |
| BDC components | [SAP Learning: architecture](https://learning.sap.com/courses/introducing-sap-business-data-cloud/outlining-the-architecture-of-sap-business-data-cloud_e0e3df7e-a215-4d80-8c8f-5f9689293dac) |
| Foundation Services, storage, CSN, ORD | [SAP Learning: data product architecture](https://learning.sap.com/courses/developing-detailed-knowledge-of-sap-business-data-cloud/outlining-the-technical-architecture-of-a-data-product_f8d2e05d-495c-4f1e-86ba-a7776d4313b3) |
| BW Data Product Generator | [SAP Learning: generator](https://learning.sap.com/courses/sap-business-data-cloud/working-with-the-sap-bw-data-product-generator_cc902b96-f0f2-4e36-9003-78c6b6503ecb), [BW in private cloud](https://learning.sap.com/courses/modernizing-sap-bw-with-sap-business-data-cloud/lifting-sap-bw-to-sap-business-data-cloud) |
| Replication flows | [SAP Learning: replication flows](https://learning.sap.com/courses/exploring-sap-datasphere-1/working-with-replication-flows_f38ca7cf-56b7-43a0-a8ae-62da2e0613b2) |
| ECC through SLT | [Google Cloud: Datasphere with SLT](https://docs.cloud.google.com/sap/docs/sap-datasphere-slt-replication-bigquery) |
| Zero-copy sharing with Databricks | [SAP Learning: BDC Connect](https://learning.sap.com/courses/mastering-sap-data-architecture/expanding-the-open-data-ecosystem-with-sap-business-data-cloud-connect_c2baf84a-6acd-4c58-91ce-d1c52fdf6784), [Databricks: SAP BDC](https://docs.databricks.com/aws/en/delta-sharing/sap-bdc), [sharing back to SAP](https://docs.databricks.com/aws/en/opensharing/sap-bdc/share-to-sap) |

The BW private cloud statement was seen only in a search summary of the linked page, not on the page itself. Remote
tables, the SAP Analytics Cloud role and the trade-off table are general knowledge without a page listed here.
