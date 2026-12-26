# PostgreSQL data model

Gallup Again reads an existing database of synthetic Veridian Financial Group records. The [SQL schema](../database/schema.sql), [DBML model](schema.dbml) and [relationship diagram](visualizations/erd-diagram.png) describe the tables, keys, constraints and indexes. The application uses read-only transactions and validates connectivity independently of schema or data coverage. See the [root configuration guide](../README.md#private-backend-configuration) for the connection format. Obtain the authorized endpoint or tunnel from the dataset operator.

## Operator scripts

| File | Purpose |
| --- | --- |
| [`schema.sql`](../database/schema.sql) | Creates the corporate schema. Includes `DROP TABLE ... CASCADE`, so use it only on an explicitly authorized disposable target. |
| [`load_data.sql`](../database/load_data.sql) | Loads the prepared CSV set in a transaction through `psql`. It inserts records into existing tables. Run it from the repository root so its `data/…` paths resolve. |
| [`test_queries.sql`](../database/test_queries.sql) | Example schema and data inspection queries. |

The prepared CSV set is supplied separately. [Datagen](DATAGEN.md) creates a subset of the baseline data and validates it. The packaged loader expects extra files, and a freshly generated dataset may have different persona, employee and survey bindings from the presentation manifest. Confirm the target and validate every required input before an authorized load. Keep all rebuild and loading commands separate from ordinary startup and tests.

The loader uses deferred foreign keys for circular references, maps empty fields to SQL NULL and imports header-only CSVs as zero rows. Recognition logs are reserved as a schema placeholder and excluded from the loader.
