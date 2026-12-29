# Retail AI Lakehouse

[![CI](https://github.com/farias-thiago/retail-ai-lakehouse/actions/workflows/ci.yml/badge.svg)](https://github.com/farias-thiago/retail-ai-lakehouse/actions/workflows/ci.yml)
![Snowflake](https://img.shields.io/badge/Snowflake-Cortex%20AI-29B5E8?logo=snowflake&logoColor=white)
![dbt](https://img.shields.io/badge/dbt-1.12-FF694B?logo=dbt&logoColor=white)
![Microsoft Fabric](https://img.shields.io/badge/Microsoft%20Fabric-Mirroring%20%7C%20Direct%20Lake-117865)
![Power BI](https://img.shields.io/badge/Power%20BI-PBIR%20as%20code-F2C811?logo=powerbi&logoColor=black)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)

A retail lakehouse that spans **Snowflake** and **Microsoft Fabric**, built on the public Contoso V2 dataset
(2.1 million order lines). Daily batches land in Snowflake and dbt turns them into SCD Type 2 dimensions that stay
correct when changes arrive late, out of order or twice. Two AI steps run **inside the pipeline** on Snowflake Cortex:
one resolves messy loyalty sign-ups to customers, the other turns free-text reviews in four languages into grounded,
structured facts. The governed tables are mirrored into Fabric, where a notebook forecasts demand and a Direct Lake
model feeds a Power BI report.

**[Open the report](https://thiagofarias.dev/reports/retail-ai-lakehouse.html)**: an interactive snapshot of the Power BI report, with filters,
cross-filtering on click, tooltips and a light and a dark theme, plus a Pipeline health page read from Snowflake.

### At a glance

| | |
|---|---|
| **Pipeline** | 111 days replayed as daily batches; 673 files and 3,184,487 rows reconciled with 0 differences |
| **SCD Type 2** | customer, product and store histories equal the generated truth for every changed key (0 mismatches), and the incremental build equals a rebuild from scratch |
| **Entity resolution** | **98.9%** of loyalty sign-ups resolved correctly on the test months, **0 wrong links**; exact-match rules get 65.4% |
| **Review intelligence** | aspect F1 **99.4%** in four languages vs 61.9% for Cortex AI_SENTIMENT; every kept value found in the text; 0 reviews put on the wrong product |
| **Demand forecast** | eight weeks ahead, WAPE **12.5%** vs 26.8% for a seasonal naive, on a 26-week out-of-time holdout |
| **Governance** | PII tagged from one YAML declaration, masked by role, rows filtered by region; Fabric receives no personal column at all |
| **Fabric** | mirrored tables match Snowflake row for row; every Power BI measure checked against Snowflake (equal) |
| **Operations** | dbt killed mid-build and rerun: **0 rows** off production; X-Small rebuilds CORE as fast as Small (29.7 s vs 30.6 s); a new column is refused unless declared, and a breaking change stops at the dbt contract |
| **Engineering** | Snowflake setup (Terraform, 35 resources, no drift), dbt, Fabric items and the report are code; CI runs lint, 46 unit tests, dbt parse, `terraform validate` and an LLM eval gate |

Every number above was measured on the data and checked against a ground truth or an independent query. The
things that did not go as planned are written down too: a Standard-edition account without masking policies, AI
credits that the resource monitors do not see, an LLM judge that was too cautious, and bugs in my own checkers.

---

## What this project demonstrates

| Area | What is implemented |
|---|---|
| **Ingestion** | Seed load plus daily batches into a Snowflake stage, `COPY INTO` by column name, file manifest, row reconciliation, schema drift check and declared schema evolution |
| **SCD Type 2 with dbt** | History rebuilt per changed key (late, out-of-order and duplicate events), deletes as tombstones that keep facts resolvable and blank personal data, feeds that own their columns |
| **Point-in-time facts** | `fact_sales` joins each order line to the customer, product and store versions valid on its order date, and is re-resolved when a late change rewrites history |
| **GenAI in the pipeline** | Cortex `AI_COMPLETE` with JSON-schema output (Claude Haiku 4.5), `AI_EMBED` for blocking, prompt versions in the cache key, per-run call caps, token log |
| **Evaluation** | Ground truth for every AI step; dev/test split in time; baselines; re-derivation of the pipeline's decisions in Python; an eval gate in CI |
| **Governance** | PII tags, secure views that mask by role and filter rows by region, PII-free publish tables for Fabric, verified by querying as every role |
| **Microsoft Fabric** | Snowflake mirroring with a key-pair service user, OneLake shortcuts, Spark notebook, Direct Lake semantic model (TMDL), Power BI report (PBIR), data pipeline |
| **Operations** | Crash recovery proven on a zero-copy clone, warehouse right-sizing from billed credits, enforced dbt contracts on the published tables, a Pipeline health page |
| **Engineering** | Terraform for the Snowflake account objects, fabric-cicd deployment, dbt unit tests, pytest, GitHub Actions CI, a cost guardrail for AI credits |

---

## Architecture

```mermaid
flowchart LR
    subgraph SRC["Sources"]
        C[("Contoso V2<br/>Parquet")]
        G["Generators with ground truth<br/>CDC · sign-ups · reviews"]
    end

    subgraph SF["Snowflake"]
        RAW["RAW<br/>COPY INTO · manifest"]
        STG["STAGING<br/>dbt views, dedup"]
        CORE["CORE<br/>SCD2 dims · fact_sales"]
        AI["AI (Cortex)<br/>entity resolution<br/>review extraction"]
        MARTS["MARTS<br/>publish tables, no PII"]
        SEC["SECURE<br/>masked views for analysts"]
    end

    subgraph FAB["Microsoft Fabric"]
        MIR["Mirrored database<br/>(Delta in OneLake)"]
        LH["Lakehouse<br/>shortcuts + forecast tables"]
        NB["Notebook<br/>LightGBM forecast"]
        SM["Direct Lake<br/>semantic model"]
        PBI["Power BI report"]
    end

    C --> RAW
    G --> RAW
    RAW --> STG --> CORE
    STG --> AI --> CORE
    CORE --> MARTS
    CORE --> SEC
    MARTS -- "mirroring<br/>(key-pair user)" --> MIR
    MIR -- shortcuts --> LH
    LH --> NB --> LH
    LH --> SM --> PBI
```

Snowflake does the data engineering and the GenAI. Fabric gets only what it needs, already governed, and does the
ML and the reporting. That split also follows two facts checked before building: Fabric AI functions do not run on
trial capacity, and Fabric mirroring of Snowflake does.

![Fabric workspace](docs/images/fabric-workspace.png)

---

## Data

[Contoso V2](https://github.com/sql-bi/Contoso-Data-Generator-V2-Data) (SQLBI, MIT license), release `ready-to-use-data-2024`, file `parquet-1m.7z`:

| Table | Rows |
|---|---|
| orders | 875,901 |
| order lines | 2,098,633 |
| customers | 104,990 |
| products / stores | 2,517 / 74 |
| exchange rates | 91,325 |

Orders up to 2023-12-31 are the **seed**; January 1 to April 20, 2024 (111 days, 105,449 order lines) arrive as
**daily batches**. Contoso has no change history, no messy second source and no free text, so three generators add
them, each with a ground-truth file the pipeline never reads:

- **CDC feeds** for customers, products and stores: 1,783 real changes delivered as 1,881 events, with 10% arriving
  late, 5% delivered twice, same-day follow-ups, out-of-order pairs and erasure requests.
- **Loyalty sign-ups** (2,763): hand-typed copies of existing customers with nicknames, typos, swapped names, a day
  and month swapped in the birthday, missing birthdays and new addresses; plus new people, namesakes of existing
  customers, family members at the same address, and people who sign up twice.
- **Reviews** (2,750) in English, Spanish, French and German about real order lines. The text may cite the order
  number and may name the product in full, by brand and model, or not at all.

## Loading and reconciliation

`load.py` uploads each batch to a stage and runs `COPY INTO` by column name. Snowflake skips files it already loaded,
so a rerun is a no-op. Every file is recorded in `OPS.LOAD_MANIFEST`, and `OPS.LOAD_RECONCILIATION` compares the
rows each file should have with the rows that landed. A file with a column the RAW table lacks fails the load instead
of losing the column (schema drift check); see [Schema drift and evolution](#schema-drift-and-evolution) for how a
new column gets in on purpose. Result: 673 files, 3,184,487 rows, 0 differences.

## SCD Type 2

Change feeds deliver late, out of order and twice. A `MERGE` that only closes the current version cannot place an
event that happened *before* the current version, so the dimensions are built differently: every run takes the keys
that received new events, **rebuilds their whole history** from the snapshot and all their events in event time, and
replaces those keys (dbt incremental, `delete+insert` on the business key). The macro
[`scd2_history`](dbt/macros/scd2_history.sql) implements the rules:

- events ordered by event time, then event id; duplicates removed in staging;
- an update that changes nothing tracked does not open a version;
- an erasure opens a final version that keeps the non-personal attributes (so facts still resolve) and blanks the
  personal ones;
- a second feed can own some columns: loyalty enrollment (from entity resolution) sets the loyalty columns and
  leaves addresses alone, while CDC does the opposite. Each column takes its value from the latest row that supplies it.

`fact_sales` joins each order line to the versions valid on its order date. When a late change rewrites a key's
history, the lines that point at that key are re-resolved in the same run.

**Proofs** (scripts in `src/retail_lakehouse/`, run after the full replay):

| Check | Result |
|---|---|
| `verify_scd2`: expected history rebuilt in Python from seed + truth, compared version by version | customer 1,349 keys / 2,965 versions, product 156 / 317, store 6 / 12: **0 mismatches** |
| same, for the fact: city valid on the order date for every line of a changed customer | 28,025 lines, **0 wrong** |
| `verify_rebuild`: zero-copy clone of the incremental tables, `--full-refresh`, `EXCEPT` both ways + row counts | 4 tables, **0 rows** only on one side |
| dbt unit tests: out-of-order events and no-ops, erasure tombstone, two feeds owning their columns | pass; and fail when an expectation is altered |

## Entity resolution with Cortex

Loyalty sign-ups have no customer key, so each one is matched to a customer, to an earlier sign-up of the same
person, or declared a new person, who becomes a new **golden customer** in `dim_customer`.

1. **Blocking** (always within the country): Soundex of surname + birth year, swapped given/surname, birthday or the
   same date with day and month swapped, postcode + house number, given + surname sounds, and the 5 nearest records
   by `AI_EMBED` similarity. Candidates include every known version of a customer, so an old address still matches.
   Blocking recall: **1,879 of 1,881** linkable sign-ups have their true match among the candidates.
2. **Score**: Jaro-Winkler on names (both orientations), birthday exact / swapped / missing / different, postcode,
   house number, street similarity.
3. **LLM judge** (`AI_COMPLETE`, Claude Haiku 4.5, JSON schema) only for the ambiguous band of scores, at most 3
   candidates per sign-up: 1,652 calls in total. Answers are cached by (both record texts, prompt version, model).
4. **Decision**: the best accepted candidate; chains through earlier sign-ups resolve with a recursive CTE.
   Decisions are final, so history does not change under the reports.

Thresholds were chosen on **January** sign-ups only; the results below are **February to April** (1,980 sign-ups),
all methods deciding from the same candidates:

| Method | Accuracy | Link precision | Link recall | Wrong links |
|---|---|---|---|---|
| Exact keys (name + birthday, or surname + birthday + postcode) | 65.4% | 100% | 51.6% | 0 |
| Embedding similarity only | 90.5% | 80.3% | 87.3% | 303 |
| Fuzzy score, no LLM | 97.9% | 100% | 97.1% | 0 |
| **Fuzzy score + LLM judge (pipeline)** | **98.9%** | **100%** | **98.5%** | **0** |

Namesakes, family members at the same address and brand-new people: 100% correct. Repeat sign-ups: 98.0%.

**What the LLM adds, and its limits.** The first prompt rejected every pair where only the name matched (a customer
who moved and left the birthday blank): 0 of 8 such true pairs in January. The second version tells the judge how
many customers in the country share that exact name (term-frequency adjustment, as record-linkage tools do) and
recovered part of them; I stopped there rather than tune a prompt on eight examples. The judge is cautious on
purpose: merging two different people mixes their personal data and purchases, which is worse than a duplicate.
It did say "same person" twice wrongly, and both times a higher-scoring true match won.

Sign-ups from customers who had asked for erasure before signing up are not linked (their personal data is gone),
and the evaluation expects a new customer there.

## Review intelligence

`AI_COMPLETE` with a JSON schema extracts, per review: language, order number, product mention, and each aspect
(quality, delivery, price, packaging, support) with its sentiment and the **verbatim evidence**. Then plain SQL:

- **Grounding**: evidence and product mention must appear in the text (case and whitespace normalized); an order
  number must stand alone, not inside a model code. Ungrounded values are dropped and counted.
- **Matching** to the customer's order lines delivered in the 30 days before the review: by order number, product
  mention, or the only candidate. When the order is known but it holds several products, the review is matched to
  the order only. Without evidence it stays unmatched: a guess would put it on the wrong product.

Results on **February to April** (2,012 reviews; prompt iterated on January only):

| | Pipeline | Baseline |
|---|---|---|
| Aspect F1 | **99.4%** | 61.9% (Cortex `AI_SENTIMENT` with the aspects as categories) |
| Language | 100% | |
| Values grounded in the text | 100% | |
| Order number | 100% exact, 0 false | |
| Reviews tied to one product | 85.2%, **0 wrong** | 54.3% (customer's latest line) |
| Reviews tied to their order | 90.1%, 0 wrong | |

Aspect F1 by language: German 99.6%, English 99.5%, Spanish 98.7%, French 97.8%. The 272 reviews that name neither
the order nor the product, from customers with several recent purchases, stay unmatched by design. `AI_SENTIMENT`
scores every category it is given, so it reports opinions on aspects the review never mentions (45% precision).

What January taught: the model read "125" inside the model code "E125" as an order number (fixed with token-level
grounding); grounding dropped correct product mentions because Contoso brand names carry double spaces that the
LLM normalizes (fixed in the comparison, no new LLM call); neutral sentences such as "Just got my package" became a
delivery opinion (fixed in prompt v2).

## Evaluating the LLM steps: a gate in CI

`evaluate_er` and `evaluate_reviews` score the pipeline against the ground truth, write `evals/*_metrics.json`, and
**re-derive** the pipeline's decisions independently in Python (0 differences for entity resolution, 0 for
grounding). `eval_gate`, run in CI without a Snowflake connection, fails when:

- any test-period metric drops below the committed baseline, or a wrong link / wrong product match appears;
- a prompt version in the dbt macros differs from the version the committed metrics were produced with (a prompt
  change needs a new evaluation).

Both conditions were checked by breaking them on purpose.

## Governance

Plan A was tag-based masking policies and row access policies. The trial account turned out to be **Standard
edition**, where neither exists (`Unsupported feature 'MASKING POLICY'`). So the controls are built from what
Standard has, and one declaration drives them all:

```yaml
- name: surname
  config: {meta: {pii: name}}
```

- **Classification**: a dbt post-hook tags each declared column `GOVERNANCE.PII = <kind>` on every build (a rebuild
  creates a new table without tags).
- **Analysts** read only the `SECURE` schema: secure views that mask declared columns unless the session holds
  `RETAIL_PII_READER` (first letter of names, birth year only, email domain, coordinates to ~10 km) and keep each role
  to the store countries mapped to it in `GOVERNANCE.REGION_ACCESS`. No reader role can query RAW, STAGING, CORE or AI.
- **Fabric** reads through `RETAIL_FABRIC_MIRROR`, granted only six publish tables, none with a personal column
  (`dim_customer_public` carries an age band instead of a birth date). Personal data never leaves Snowflake, masked or not.

`verify_governance` queries as every role, with secondary roles off (otherwise a session inherits every role of the
user and the checks pass for the wrong reason):

| Role | Sees |
|---|---|
| `RETAIL_ANALYST` | 109,366 customer versions × 11 PII columns, every value equal to its expected masked form; all 2,098,633 order lines |
| `RETAIL_PII_READER` | the raw values |
| `RETAIL_ANALYST_EU` | 407,723 order lines, DE/FR/GB/IT/NL only |
| `RETAIL_ANALYST_NA` | 803,944 order lines, US/CA only |
| `RETAIL_FABRIC_MIRROR` | the six publish tables; denied on CORE.DIM_CUSTOMER and SECURE |

The check found a real leak on its first run (the mirror role still inherited the reader role from an earlier
version of the setup) and, later, a bug in itself: Python rounds ties to even, Snowflake away from zero.

| | |
|---|---|
| ![Row security](docs/images/snowflake-row-security-eu.png) | ![Masked customers](docs/images/snowflake-masking-analyst.png) |
| ![Denied](docs/images/snowflake-core-denied.png) | ![PII tags](docs/images/snowflake-pii-tags.png) |

## Cost

Billed credits from `METERING_DAILY_HISTORY`, account creation to 12/29/2026:

| | Credits |
|---|---|
| Warehouse compute (XS, auto-suspend 60 s): loads, dbt, checks, the recovery and size tests | 4.4 |
| Cloud services, mostly the Fabric mirror polling on idle days (see below) | 0.6 |
| Cortex `AI_COMPLETE`, Claude Haiku 4.5: 7.46M tokens over two prompt versions per use case | 6.6 |
| Cortex `AI_SENTIMENT` (baseline only) | 0.9 |
| Cortex `AI_EMBED`: 108k record texts | 0.1 |

**Warehouse resource monitors do not see AI credits**: at one point the monitors showed 3.4 credits while Cortex had
used 7.5 more. So every dbt run now starts by summing the account's AI credits over 30 days from `ACCOUNT_USAGE` and
refuses to run above a budget; the per-run LLM call caps stay as the first line of defence, because `ACCOUNT_USAGE`
lags. Per token, `AI_SENTIMENT` cost 1.8 times as much as Haiku and scored far lower. Every LLM call is logged with
its prompt version and tokens in `OPS.LLM_CALLS`.

![LLM calls](docs/images/snowflake-llm-calls.png)

**An idle mirror is not free.** On days when no warehouse ran, Snowflake still billed about 0.11 credits a day. All of
it was the Fabric mirroring user: 7,680 queries a day, a poll every 22 seconds. Cloud services are free only up to
10% of the day's warehouse compute, and with no compute none of it is free: about 3.3 credits a month for a mirror
of tables that change once a day. Pausing the mirror between loads, or giving it a longer interval, would remove it.

## Operations

The report's **Pipeline health** page shows the numbers below, read from Snowflake (load reconciliation,
`ACCOUNT_USAGE`) and from the verification runs; `python -m retail_lakehouse.pipeline_health` collects them.

**Crash recovery.** `verify_recovery` clones the database (zero-copy) and starts a full rebuild of CORE there, then
kills dbt with `SIGKILL` once two models have finished, as a crashed or cancelled deployment would. Each model is a
single `CREATE OR REPLACE`, so every table is either the old version or the new one, never half-written. After the
crash and after the rerun, CORE in the clone equals production: 0 rows on either side only, for all four tables
(109,366 customers, 2,678 products, 80 stores, 2,098,633 order lines).

**Right-sizing.** The same CORE rebuild took 29.7 s on X-Small and 30.6 s on Small. A Small warehouse costs twice
the credits per hour for no gain, because the build is a chain of dependent models, not one large scan. Billed
credits came from `WAREHOUSE_METERING_HISTORY` hours later: 0.039 on X-Small for the crashed run and the rerun
together, 0.0585 on Small for one rebuild (each resume bills at least a minute). The warehouse stays X-Small.

**Contracts.** The six published tables, the ones Fabric mirrors, have enforced dbt contracts: every column with its
type. A model change that retypes or drops a column fails its build before anything is written, so the mirror and the
Power BI model never see it. The three of them built incrementally in CORE also use `on_schema_change: fail`.

### Schema drift and evolution

`verify_schema_evolution` runs on a clone. A new day of reviews arrives with a column nobody has seen,
`helpful_votes`:

| Change | What happens |
|---|---|
| New column, not declared | The load refuses the file (`COPY` would drop the column silently): 0 rows land |
| New column, declared (`load --allow-new-columns`) | `ALTER TABLE ADD COLUMN` with the file's type, a row in `OPS.SCHEMA_CHANGES`, 24 rows loaded; older rows read NULL |
| The new column downstream | Nothing changes: staging selects its columns, so the column waits until a model chooses to use it |
| A published model retypes a column | The build stops on the contract |
| A published model drops a column | The build stops on the contract |

### Infrastructure as code

`terraform/snowflake` manages the account objects: the warehouse, both resource monitors, seven roles and their
hierarchy, warehouse grants, the database, eight schemas, the PII tag and the mirror's service user. They were
created by the SQL setup first and then imported (35 resources); the plan now shows no differences, which is the drift
check. `scripts/tf.sh` reads the credentials from the personal config, the state stays local and out of Git, and CI
runs `terraform fmt -check` and `validate`. Tables and views stay in dbt.

## Microsoft Fabric

**Mirroring.** A Snowflake service user with key-pair auth (`FABRIC_MIRROR_SVC`), a Fabric connection of type
KeyPair created through the REST API, and a mirrored database restricted to the six publish tables. dbt enables
change tracking on them. All six match Snowflake row for row. The mirror polls Snowflake every 22 seconds without
resuming the warehouse, which still costs cloud services credits (see [Cost](#cost)). When dbt recreates a table, the mirror reseeds it on its own (about two
minutes for 109k rows); incremental tables send only their changes.

![Mirror status](docs/images/fabric-mirror-status.png)

**Lakehouse and forecast.** `lh_retail` holds OneLake shortcuts to the mirrored tables and the tables the notebook
writes. The forecasting code is [`forecast.py`](src/retail_lakehouse/forecast.py), tested locally and inlined into
the notebook at deploy time. Weekly units per store region × category (32 series), eight weeks ahead: every feature
is known eight weeks before the week it predicts, and a unit test proves it by changing the last seven weeks and
checking that no feature moves. On the last 26 complete weeks, held out:

| Model | WAPE | Bias |
|---|---|---|
| **LightGBM** (one global model) | **12.5%** | −8.2% |
| Moving average of 4 weeks | 26.3% | +4.1% |
| Seasonal naive (same week last year) | 26.8% | +23.1% |

LightGBM beats the seasonal naive in 28 of 32 series. The Fabric run reproduces the local backtest to the fourth
decimal.

**Semantic model and report.** A Direct Lake model in TMDL over the lakehouse, with relationships on the SCD2
version keys, so a sale shows the customer and product as they were on its date. Every measure was compared with
the same figure computed in Snowflake (net sales, units, orders, customers, loyalty share, reviews, rating,
sentiment, match rate, golden customers): all equal. The report is generated by
[`report_builder.py`](fabric/report_builder.py) in PBIR format.

The report design is code too: one declaration per page drives both the page background (HTML rendered to a 2x PNG:
sidebar with labeled navigation, header with breadcrumb and slicers, card and panel frames) and the visuals placed on
it, styled by a custom theme. The same declaration builds two reports, a dark one and a light one, so the
screenshots below follow your GitHub theme. An Information & rules page explains how the report is built,
every measure and how the comparisons work. Each KPI card shows the value, its context, a weekly sparkline and two
comparisons: YoY over the same dates one year earlier (2024 has sales only through April 20, so the prior year stops
there too) and QoQ, the last quarter in the selection against the one before over the same number of days. Both
were checked against Snowflake. One data color (blue), gray for prior year and baselines, green and red only for
good and bad changes; positive vs negative mentions use blue vs red, because green vs red fails the color-vision
check for deuteranopes.

| | |
|---|---|
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/powerbi-sales.png"><img src="docs/images/powerbi-sales-light.png" alt="Sales"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/powerbi-loyalty.png"><img src="docs/images/powerbi-loyalty-light.png" alt="Loyalty"></picture> |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/powerbi-reviews.png"><img src="docs/images/powerbi-reviews-light.png" alt="Reviews"></picture> | <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/powerbi-forecast.png"><img src="docs/images/powerbi-forecast-light.png" alt="Forecast"></picture> |
| <picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/powerbi-guide.png"><img src="docs/images/powerbi-guide-light.png" alt="Information and rules"></picture> | |

**Interactive HTML snapshot.** [`fabric/report/build_html_report.py`](fabric/report/build_html_report.py) runs DAX on
the semantic model and writes a self-contained, interactive copy of the report
([published here](https://thiagofarias.dev/reports/retail-ai-lakehouse.html)): filter bars on every page (year,
month, store country, category, membership, continent, age band; language, rating, aspect; region), Power BI-style
cross-filtering when you click a bar, and tooltips (Apache ECharts, embedded). Distinct counts stay exact under any
filter: orders come from an order cube (or per-category distinct orders) and customers from a customer × period
table, and YoY and QoQ follow the model's own period rules, including the April 20, 2024 cap. Before the page is
written, its JavaScript runs in Node and must reproduce the model's measures on 20 KPIs across five views (2023 and
2024 sales, loyalty, reviews, forecast), or the build stops. Each page says in a highlighted box what the AI does
inside the pipeline.

**Fabric App.** Besides the report, [`app/`](app) is a Fabric App (Rayfin, React, Tailwind) built from Microsoft's
Analytics template: a one-page showcase in the same type and colors as the report, where every number is a live
DAX query against the Direct Lake model (13 queries in `app/src/queries`, each run through the same SDK the app uses
before it went in). It is deployed with `rayfin up` as an AppBackend item in the same workspace, light and dark.

| | |
|---|---|
| ![Fabric App overview](docs/images/fabric-app-overview.png) | ![Fabric App reviews, dark](docs/images/fabric-app-reviews-dark.png) |

**Deployment.** `fabric/bootstrap.py` creates the workspace and the connection (the only pieces with environment
facts and a secret). `fabric/deploy.py` publishes everything else from `fabric/workspace` with fabric-cicd, in stages,
filling placeholders from the workspace so no tenant id lives in Git. `pl_weekly_forecast` runs the notebook; the
mirror and Direct Lake keep everything else current.

## What did not go as planned

- **Standard edition**: no masking or row access policies; replaced by tags + secure views + PII-free publish tables.
- **AI credits invisible to resource monitors**: found by reconciling `METERING_DAILY_HISTORY`; added a budget check.
- **`CONCAT_WS` returns NULL when any part is NULL**: every sign-up without a middle initial lost its text and its
  embedding, and blocking recall fell to 84%. Found because recall was measured separately from accuracy.
- **A first, over-cautious judge prompt**: 0 of 8 name-only matches; v2 added name frequency.
- **An idle mirror bills credits**: about 0.11 a day in cloud services with no warehouse running, found on the
  metering history and traced to the mirror's user in `QUERY_HISTORY`.
- **dbt-snowflake builds transient tables by default**, and Fabric mirroring skips transient tables: switched to
  permanent tables before mirroring.
- **Checker bugs**: a regression test that passed without the fix, a string comparison that reported 1,233 false
  mismatches, Python's banker's rounding in the masking check. Each checker was fixed and then verified by breaking
  the thing it checks.
- **fabric-cicd details**: shortcuts need a feature flag; a report's relative model path did not resolve under macOS
  `/private/var`; LightGBM's MLflow autologging created a workspace item outside Git (turned off).

## Repository layout

```
snowflake/setup/        account, database, governance and mirror-user setup (SQL)
src/retail_lakehouse/
  landing.py, load.py   seed/batch split, COPY INTO, manifest, reconciliation, drift check
  generate/             CDC, sign-up and review generators with ground truth
  replay.py             daily loop: load a batch, dbt build
  verify_*.py           SCD2 vs truth, incremental vs rebuild, ER incremental, governance by role, crash recovery,
                        schema evolution
  pipeline_health.py    loads, credits, mirror and dbt numbers for the report's Pipeline health page
  evaluate_*.py         ER and review evaluation, baselines, re-derivation; eval_gate.py for CI
  forecast.py           weekly demand forecast and backtest
  fabric_api.py         Fabric REST client (personal Azure CLI profile)
dbt/
  models/staging, core, ai, marts, secure, ops
  macros/               scd2_history, governance, prompts, AI budget guard
terraform/snowflake/    warehouse, monitors, roles, grants, database, schemas, tag, service user (imported)
fabric/
  bootstrap.py, deploy.py, report_builder.py
  report/               interactive HTML snapshot of the report, with the Pipeline health page
  workspace/            mirrored database, lakehouse, notebook, pipeline, semantic model, report (Git format)
app/                    Fabric App (Rayfin): live DAX showcase over the Direct Lake model
evals/                  committed metrics and baselines
tests/                  pytest (generators, loader, evaluation, gate, forecast)
```

## How to run

```bash
uv sync --all-groups
cp .env.example .env    # Snowflake account and Fabric tenant; every script refuses any other account
# Snowflake: account, roles, database, governance (scripts/snow.sh wraps the Snowflake CLI)
scripts/snow.sh sql -f snowflake/setup/00_account.sql
scripts/snow.sh sql -f snowflake/setup/01_database.sql
scripts/snow.sh sql -f snowflake/setup/02_governance.sql

# data: extract Contoso V2 parquet-1m.7z into data/raw/contoso, split it, generate the feeds, load the seed
python -m retail_lakehouse.landing
python -m retail_lakehouse.generate
python -m retail_lakehouse.load seed
scripts/dbt.sh build

# replay the 111 days, then prove the results
python -m retail_lakehouse.replay 2024-01-01 2024-04-20
python -m retail_lakehouse.verify_scd2
python -m retail_lakehouse.verify_rebuild
python -m retail_lakehouse.evaluate_er --check
python -m retail_lakehouse.evaluate_reviews --check
python -m retail_lakehouse.verify_governance

# operations: crash recovery and warehouse sizes (finish hours later, once ACCOUNT_USAGE has the credits),
# schema drift and evolution, the Pipeline health numbers, the Terraform drift check
python -m retail_lakehouse.verify_recovery run
python -m retail_lakehouse.verify_recovery finish
python -m retail_lakehouse.verify_schema_evolution
python -m retail_lakehouse.pipeline_health
scripts/tf.sh plan -detailed-exitcode

# Fabric: mirror user, workspace + connection, then every item
scripts/snow.sh sql -f snowflake/setup/03_fabric_mirror.sql -D "mirror_public_key=..."
python fabric/bootstrap.py
python fabric/deploy.py
python fabric/run_notebook.py
python fabric/report/build_html_report.py

# Fabric App: register the model (see app/fabric.example.yaml), then deploy
cd app && npm install && npx rayfin login --tenant <tenant-id>
npx rayfin up --workspace-id <workspace-id> --item-name "Retail AI Lakehouse App"
```

## Data credit

Contoso Data Generator V2 by [SQLBI](https://www.sqlbi.com/), released under the MIT license. Customer names and
addresses in Contoso are synthetic; the sign-ups, change feeds and reviews are generated by this project.
