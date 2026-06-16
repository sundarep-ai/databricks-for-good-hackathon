-- ============================================================================
-- facility_claim_evidence.sql
-- Per-facility specialty claim auditing via ai_query (Databricks Foundation Model APIs)
--
-- Verified against the official ai_query + structured-outputs docs (2026-06):
--   * Anthropic Claude endpoints accept ONLY responseFormat type "json_schema"
--     ("json_object" is NOT supported for Claude) -> json_schema is correct here.
--   * With failOnError => false, ai_query returns STRUCT<response, errorMessage>.
--     The payload field is `response` (NOT `result`); `errorMessage` is NULL on success.
--   * With responseFormat = json_schema, `response` is a JSON STRING, so it must be
--     parsed with from_json() before nested fields can be read (see step 3).
--   * json_schema limits: <= 64 keys, no pattern/anyOf/oneOf/allOf/$ref/prefixItems.
--     `additionalProperties:false` is not required; this schema complies.
--
-- Requirements: Serverless / Pro SQL warehouse (not Classic), DBR 15.4 LTS+ recommended.
-- ============================================================================


-- ----------------------------------------------------------------------------
-- 0) source data
--    The facilities data already exists as a Delta table:
--      databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
--    No CSV ingestion is needed. (The column-shift corruption is already baked into
--    the data and is exactly what the LLM audit in step 2 is designed to catch.)
--    NOTE: this source catalog appears to be a shared/Marketplace dataset and is
--    likely READ-ONLY, so the output tables below are written to workspace.default.
--    Repoint the three workspace.default.* targets if you have another writable schema.
-- ----------------------------------------------------------------------------


-- ----------------------------------------------------------------------------
-- 1) one row per facility: deduped candidate specialties + assembled evidence text
-- ----------------------------------------------------------------------------
CREATE OR REPLACE TEMP VIEW facility_claims_input AS
SELECT
  unique_id,
  name,
  -- Assumes `specialties` is a STRING holding a JSON array (as in the source CSV).
  -- If it is already an ARRAY<STRING> in the Delta table, drop from_json and use:
  --   array_distinct(coalesce(specialties, cast(array() AS ARRAY<STRING>))) AS specialties_list
  array_distinct(
    coalesce(from_json(specialties, 'ARRAY<STRING>'), cast(array() AS ARRAY<STRING>))
  ) AS specialties_list,
  substr(
    concat_ws('\n',
      concat('FACILITY: ', coalesce(name, ''), ' | ',
             coalesce(address_city, ''), ', ', coalesce(address_stateOrRegion, '')),
      concat('DESCRIPTION: ', coalesce(description, '')),
      concat('CAPABILITY: ',  coalesce(capability, '')),
      concat('PROCEDURE: ',   coalesce(procedure, '')),
      concat('EQUIPMENT: ',   coalesce(equipment, ''))
    ), 1, 8000
  ) AS evidence_text
FROM databricks_virtue_foundation_dataset_dais_2026.virtue_foundation_dataset.facilities
WHERE name IS NOT NULL;


-- ----------------------------------------------------------------------------
-- 2) ONE ai_query per facility
--    Test with `... FROM facility_claims_input WHERE size(specialties_list) > 0 LIMIT 50`
--    first to bound cost, then run the full table.
--
--    Endpoint: substitute any chat FM endpoint in your workspace
--    (Serving -> Foundation Model APIs). Claude requires json_schema (used below).
-- ----------------------------------------------------------------------------
CREATE OR REPLACE TABLE workspace.default.facility_claim_evidence AS
SELECT
  unique_id,
  name,
  ai_query(
    'databricks-claude-sonnet-4',
    concat(
      'You audit a corrupted healthcare-facility record assembled from many scraped pages; it may have MERGED several different facilities. ',
      'For the facility named below, judge EACH candidate specialty against the EVIDENCE TEXT.\n',
      'tier 0=not supported (only in the list); 1=asserted in prose only; 2=a named procedure/service; 3=named equipment AND procedure / physical infrastructure.\n',
      'same_facility=false if the supporting span clearly describes a DIFFERENT facility (different name/city). ',
      'spans = verbatim text copied exactly from the evidence (empty if tier 0).\n\n',
      'CANDIDATE SPECIALTIES: ', to_json(specialties_list), '\n\nEVIDENCE TEXT:\n', evidence_text
    ),
    responseFormat => '{"type":"json_schema","json_schema":{"name":"facility_claims","strict":true,"schema":{
      "type":"object","properties":{"claims":{"type":"array","items":{"type":"object",
      "properties":{"specialty":{"type":"string"},"tier":{"type":"integer"},
      "spans":{"type":"array","items":{"type":"string"}},"same_facility":{"type":"boolean"}},
      "required":["specialty","tier","spans","same_facility"]}}},"required":["claims"]}}}',
    failOnError => false
  ) AS llm   -- STRUCT<response STRING, errorMessage STRING>; `response` holds the JSON string
FROM facility_claims_input
WHERE size(specialties_list) > 0;


-- ----------------------------------------------------------------------------
-- 3) flatten to one row per (facility, specialty) -> export THIS table back here
--    With failOnError=>false the payload is under `.response` (NOT `.result`), and
--    because responseFormat is json_schema it is a JSON STRING, so parse it with
--    from_json() before exploding. Rows that errored have response=NULL and are
--    skipped (errorMessage IS NULL filter); explode(NULL) would yield no rows anyway.
-- ----------------------------------------------------------------------------
CREATE OR REPLACE TABLE workspace.default.claim_evidence_flat AS
SELECT
  e.unique_id,
  e.name,
  c.specialty,
  c.tier,
  c.same_facility,
  to_json(c.spans) AS spans_json
FROM workspace.default.facility_claim_evidence e
LATERAL VIEW explode(
  from_json(
    e.llm.response,
    'STRUCT<claims:ARRAY<STRUCT<specialty:STRING,tier:INT,spans:ARRAY<STRING>,same_facility:BOOLEAN>>>'
  ).claims
) t AS c
WHERE e.llm.errorMessage IS NULL;
