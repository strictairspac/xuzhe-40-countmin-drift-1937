SAMPLE = {
    "width": 2,
    "depth": 1,
    "hash_seed": 77,
    "minimum_count": 10,
    "minimum_increase": 4,
    "cohorts": [
        {"period": "baseline", "desk": "EAST", "receipts": [
            {"receipt_id": "B-01", "reason": "MISSING-STONE", "quantity": 4},
            {"receipt_id": "B-02", "reason": "MIXED-BOX", "quantity": 9},
        ]},
        {"period": "current", "desk": "EAST", "receipts": [
            {"receipt_id": "C-01", "reason": "MISSING-STONE", "quantity": 7},
            {"receipt_id": "C-02", "reason": "LOOSE-LID", "quantity": 2},
            {"receipt_id": "C-03", "reason": "MIXED-BOX", "quantity": 10},
        ]},
        {"period": "current", "desk": "WEST", "receipts": [
            {"receipt_id": "C-04", "reason": "MISSING-STONE", "quantity": 6},
            {"receipt_id": "C-05", "reason": "CRACKED-BOARD", "quantity": 2},
        ]},
    ],
}
