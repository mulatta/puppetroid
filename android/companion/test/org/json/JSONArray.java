package org.json;

import java.util.ArrayList;
import java.util.List;

public class JSONArray {
    public final List<Object> values = new ArrayList<>();

    public JSONArray put(Object value) {
        values.add(value);
        return this;
    }
}
