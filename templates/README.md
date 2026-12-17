# target-precoro Configuration

Configuration reference for the Precoro Singer target. Every stream is sent to precoro-ms-integrations (`POST /api/hotglue/v1/import/<stream>`, batches of up to 500), which writes it to Precoro after the job. Streams: `suppliers`, `items`, `itemcustomfields`, `documentcustomfields`, `legalentities`, `locations`, `taxes`, `paymentterms`, `payments`; any other stream fails the job.

---

## Configuration options

### Authentication

Every tenant sets these three; the import is sent to precoro-ms-integrations with them.

#### `url` (string, required)
Base URL of precoro-ms-integrations: `"https://gateway.precoro.com/integrations"` (prod) or `"https://gateway.precorino.com/integrations"` (dev).

#### `companyId` (string or integer, required)
Precoro company id.

#### `secret` (string, required)
HotGlue signing secret of that precoro-ms-integrations environment (`HOTGLUE_SIGNING_SECRET`); every request is signed with it.

#### `AccountSetup` (object, optional)
Only for tenants using AccountSetup (e.g. Dynamics BC with several legal entities); its own `url`, `secret` and `companyId` are used for the AccountSetup calls only.
- `enabled` (boolean): turns the AccountSetup mapping on.
- `url`, `secret`, `companyId`: as above.
- `integrationType` (string): the ERP, e.g. `"dynamics-bc"`.

### Default values

#### `default_values` (array, optional)
List of default field values applied to records per stream before sending them. Each item must include `stream`, `field`, `value`, and `type`. Only entries whose `stream` matches the current stream name (case-insensitive) are applied.
- **Default**: `[]`
- **Item fields**:
  - `stream` (string): Stream name (e.g. `"suppliers"`, `"items"`).
  - `field` (string): Field name to set.
  - `value` (string): Value to set (converted according to `type`).
  - `type` (string): One of `"string"`, `"int"`, `"float"`, `"bool"` (or `"boolean"`).
- **Example**: `[{"stream": "suppliers", "field": "enable", "value": "true", "type": "bool"}]`

### Only update existing records

#### `only_update_existing_records` (array, optional)
When set, records for the listed tables are only updated; new records are skipped. Useful to avoid creating duplicates when syncing only changes to existing entities.
- **Default**: `[]`
- **Item fields**:
  - `table` (string): For regular streams, the stream name (e.g. `"suppliers"`, `"items"`). For item/document custom fields, a label for the field (not used to find it).
  - `custom_field_id` (integer): For item/document custom fields, the Precoro id of the field whose new options are skipped. An entry without it is ignored.
  - `is_dcf` (boolean): `true` for document custom fields; `false` otherwise.
  - `is_icf` (boolean): `true` for item custom fields; `false` otherwise.
- **Example (regular stream)**: `{"table": "items", "is_icf": false, "is_dcf": false}`
- **Example (item custom field)**: `{"table": "My Item Field", "custom_field_id": 17, "is_icf": true, "is_dcf": false}`
- **Example (document custom field)**: `{"table": "Doc Field Name", "custom_field_id": 23, "is_icf": false, "is_dcf": true}`

---

## Example: minimal config

Only the required options:

```json
{
  "url": "https://gateway.precoro.com/integrations",
  "companyId": 12345,
  "secret": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
}
```

---

## Example: complete config

All options with sample values:

```json
{
  "url": "https://gateway.precoro.com/integrations",
  "companyId": 12345,
  "secret": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
  "AccountSetup": {
    "enabled": true,
    "url": "https://gateway.precoro.com/integrations",
    "secret": "xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
    "companyId": 12345,
    "integrationType": "dynamics-bc"
  },
  "default_values": [
    {
      "stream": "suppliers",
      "field": "enable",
      "value": "true",
      "type": "bool"
    }
  ],
  "only_update_existing_records": [
    {"table": "items", "is_icf": false, "is_dcf": false},
    {"table": "My Item Field", "custom_field_id": 17, "is_icf": true, "is_dcf": false}
  ]
}
```
