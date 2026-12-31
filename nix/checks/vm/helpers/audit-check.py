import hashlib
import json
from collections import Counter


# The console of the test driver now and then drops a part of a long output.
def whole_lines(machine, command):
    name = f"lines-{machine.name}"
    machine.succeed(f"{command} > /tmp/shared/{name}")
    return (machine.shared_dir / name).read_text().split("\n")[:-1]


def ledger(machine):
    return whole_lines(machine, "cat /var/lib/puppetroid/audit/metadata-*.jsonl")


def check_audit(machine, peer, ran, kinds, absent):
    for _ in range(30):
        journal = whole_lines(machine, "journalctl -t puppetroid-audit -o cat")
        kept = ledger(machine)
        records = [json.loads(line) for line in kept]
        ops = Counter(
            r.get("op") for r in records if r["kind"] == "op" and r["peer"] == peer
        )
        if journal == kept and ops == ran():
            break
        machine.sleep(1)
    assert journal == kept, (len(journal), len(kept))
    assert ops == ran(), (ops - ran(), ran() - ops)
    prev = None
    for line, record in zip(kept, records):
        assert prev is None or record["prev"] == prev, record
        prev = "sha256:" + hashlib.sha256(line.encode()).hexdigest()
    ids = [record["id"] for record in records]
    assert ids == list(range(1, len(ids) + 1)), ids
    assert kinds <= {record["kind"] for record in records}, kinds
    shown = json.dumps(records, ensure_ascii=False)
    for value in absent:
        assert value not in shown, value
    print(f"audit: {len(records)} records, {ops.total()} of {peer}, the chain verifies")
