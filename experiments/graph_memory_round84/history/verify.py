"""Reproduce SQL, distinct historical answers, inference and additional accounting identities."""
from grade import grade
from freeze import load, predictions, seal


def verify():
    if not __debug__:
        raise ValueError("Run without -O")
    assert predictions() == load("forecasts.json.gz") and seal() == load("seal.json")
    ledger,summary = grade()
    assert ledger == load("ledger.json.gz") and summary == load("results.json")
    for r in ledger.values():
        d,m = r["demand"],r["methods"]
        reqs = d.get("requests",0)
        xor,adaptive = m["Xor"],m["Adaptive"]
        skipped = xor.get("sql",0) - adaptive.get("sql",0)
        assert 0 <= skipped <= d.get("ideal_extra_five_skips",0) <= d.get("five_no_wide_prefix",0)
        assert adaptive.get("sql",0) >= d.get("wide_prefix",0)
        assert m["Fused"].get("sql",0) == reqs
        assert d.get("wide_prefix",0)+d.get("only_small_prefix",0)+d.get("five_no_wide_prefix",0) == reqs
        assert d.get("empty",0)+d.get("old_only",0)+d.get("latest_hit",0) == reqs
        assert m["Fused"].get("return_rows",0) == d.get("answer_rows",0)
        assert xor.get("modeled_bytes",0)-adaptive.get("modeled_bytes",0) == 16*skipped
        for name,stats in m.items():
            get = lambda key: stats.get(key,0)
            assert get("caller_bytes") == d.get("caller_bytes",0)
            assert get("archive_bytes") == m["Fused"].get("archive_bytes",0)
            assert get("modeled_bytes") == get("blob_bytes")+8*get("return_rows")+16*get("sql")
            assert get("local_matches")+get("remote_decodes") == d.get("answer_rows",0)
            assert get("returned_key_model") == 8*get("return_rows")
            assert get("client_bytes") <= 26*get("sources")
    print("Verified 228 sessions, one global SQL per issued lookup, ordered prefixes, physical blobs and project intervals.")


if __name__ == "__main__":
    verify()
