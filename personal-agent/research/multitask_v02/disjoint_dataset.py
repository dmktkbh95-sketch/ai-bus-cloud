"""Label vocabulary from the original synthetic multitask baseline."""

INTENT_VOCAB = {'memo_search': 0, 'schedule_create': 1, 'schedule_cancel': 2, 'external_send': 3, 'abstain': 4}
SLOT_VOCAB = {'O': 0, 'B-TARGET': 1, 'I-TARGET': 2, 'B-TIME': 3, 'I-TIME': 4, 'B-RECIP': 5, 'I-RECIP': 6, 'B-QUERY': 7, 'I-QUERY': 8}
