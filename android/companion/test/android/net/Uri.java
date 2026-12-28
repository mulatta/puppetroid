package android.net;

public final class Uri {
    private final String scheme;
    private final String part;

    private Uri(String scheme, String part) {
        this.scheme = scheme;
        this.part = part;
    }

    public static Uri fromParts(String scheme, String part, String fragment) {
        return new Uri(scheme, part);
    }

    public String getScheme() {
        return scheme;
    }

    public String getSchemeSpecificPart() {
        return part;
    }
}
