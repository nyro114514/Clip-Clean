from __future__ import annotations

import time

from clipclean.rules.matcher import clean_url


def test_ten_thousand_rules_lookup_performance(service, data_env):
    store = service.store
    rules = []
    for index in range(10000):
        host = f"site{index}.example.com"
        rules.append(
            {
                "id": f"perf-rule-{index}",
                "name": f"Perf {index}",
                "enabled": True,
                "priority": 100,
                "match": {"hosts": [host]},
                "action": {"type": "query", "mode": "drop", "params": ["spm"]},
                "examples": [],
                "notes": "",
            }
        )
    start = time.perf_counter()
    store.upsert_rules(rules, source="ai")
    insert_elapsed = time.perf_counter() - start
    assert insert_elapsed < 30

    start = time.perf_counter()
    ruleset = service.build_ruleset()
    build_elapsed = time.perf_counter() - start
    assert ruleset.rules_count >= 10000
    assert build_elapsed < 5

    urls = [
        f"https://site{index * 97 % 10000}.example.com/a?x=1&spm=abc" for index in range(200)
    ]
    clean_url(urls[0], ruleset)
    start = time.perf_counter()
    for url in urls:
        output = clean_url(url, ruleset)
        assert "spm" not in output
        assert "x=1" in output
    elapsed = time.perf_counter() - start
    average = elapsed / len(urls)
    assert average < 0.001, f"average match time {average * 1000:.3f} ms"
