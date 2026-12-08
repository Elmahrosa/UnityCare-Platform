        "ix_audit_logs_hospital_sequence",
        "audit_logs",
        [sa.text("COALESCE(hospital_id, '00000000-0000-0000-0000-000000000000'::uuid)"), "sequence_num"],
        unique=True,
    )
