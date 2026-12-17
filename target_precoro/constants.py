CUSTOM_FIELD_OPTION_STREAMS = frozenset({"itemcustomfields", "documentcustomfields"})

ACCOUNT_SETUP_TIMEOUT_SECONDS = 15
ACCOUNT_SETUP_STREAMS = frozenset({"suppliers", "documentcustomfields", "itemcustomfields"})
ACCOUNT_SETUP_ENTITY_TYPES = {
    "purchaseorders": 0,
    "receipts": 4,
    "invoices": 5,
    "expenses": 6,
    "payments": 7,
    "suppliers": 8,
    "items": 9,
    "locations": 10,
    "legalentities": 11,
    "taxes": 12,
    "companyusers": 13,
    "documentcustomfieldoptions": 14,
    "itemcustomfieldoptions": 15,
    "documentcustomfields": 14,  # It's actually 16, but we are sending it as a option, not as icf/dcf
    "itemcustomfields": 15,  # It's actually 17, but we are sending it as a option, not as icf/dcf
    "attachments": 18,
}
ACCOUNT_SETUP_DEFAULT_ENTITY_TYPE = 1
ACCOUNT_SETUP_MAP_FIELDS = {
    "suppliers": "currencies[]",
    "documentcustomfields": "code",
    "itemcustomfields": "code",
}

MS_IMPORT_STREAMS = frozenset({
    "suppliers",
    "itemcustomfields",
    "documentcustomfields",
    "payments",
    "items",
    "legalentities",
    "locations",
    "taxes",
    "paymentterms",
})
MS_TIMEOUT_SECONDS = 60
MS_MAX_TRIES = 6
MS_BACKOFF_FACTOR = 2
MS_MERGED_LIST_FIELDS = ("supplierLegalEntityIds[]", "currencies[]", "dependLegalEntityIds")
MS_STATUS_QUEUED = "queued"
MS_STATUS_SKIPPED = "skipped"
ID_BACKFILL_STATUS = "id_backfill"
