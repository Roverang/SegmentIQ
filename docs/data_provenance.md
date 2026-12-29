# Data provenance

| Item | Value |
| --- | --- |
| Dataset | Online Retail II |
| Source | <https://archive.ics.uci.edu/dataset/502/online+retail+ii> |
| Download | <https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip> |
| Creator | Daqing Chen |
| DOI | <https://doi.org/10.24432/C5CG6D> |
| License | [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/legalcode): sharing and adaptation allowed with credit |
| First retrieved | 2026-12-29 |
| File | `online_retail_II.xlsx`, 45,622,278 bytes |
| Workbook SHA-256 | `bcbe73b35f5b7babf197fb0cb983a11f5d9ff929078d4aa53d171b1f2df2e980` |
| Archive SHA-256 | `572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb` |

**Citation:** Chen, D. (2012). Online Retail II [Dataset]. UCI Machine Learning Repository.
<https://doi.org/10.24432/C5CG6D>.

UCI does not publish a checksum. The values above were computed from the first download, so they
detect later changes but do not prove that the first copy was authentic. The pipeline checks the
workbook checksum before every build and stops if it differs. Each download also writes
`data/raw/provenance.json`.

**Changes made:** the worksheets are combined, identifiers are normalized, and quality flags are
added. No source row is removed and no source value is changed. The data files are not committed.
