package puppetroid.companion;

import java.util.Map;
import java.util.TreeMap;

final class Fetched {
    private final long size;
    private final TreeMap<Long, Long> ranges = new TreeMap<>();
    private boolean whole;

    Fetched(long size) {
        this.size = size;
    }

    synchronized boolean completes(long from, long to) {
        Map.Entry<Long, Long> before = ranges.floorEntry(from);
        if (before != null && before.getValue() >= from) {
            from = before.getKey();
        }
        for (Map.Entry<Long, Long> met = ranges.ceilingEntry(from);
                met != null && met.getKey() <= to;
                met = ranges.ceilingEntry(from)) {
            to = Math.max(to, met.getValue());
            ranges.remove(met.getKey());
        }
        ranges.put(from, to);
        boolean completes = !whole && from == 0 && to >= size;
        whole |= completes;
        return completes;
    }
}
