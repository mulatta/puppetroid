package puppetroid.companion;

import android.app.AlarmManager;
import android.net.Uri;
import android.os.Handler;
import android.telecom.Call;
import android.telecom.PhoneAccountHandle;
import android.telecom.Telecom;
import android.telephony.TelephonyManager;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.net.URLClassLoader;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import org.json.JSONArray;
import org.json.JSONException;
import org.json.JSONObject;

public final class Tests {
    private static final String REQUEST = "0123456789abcdef0123456789abcdef";
    private static final String OTHER = "fedcba9876543210fedcba9876543210";
    private static final String NUMBER = "5550333";
    private static final long GRACE = 30000;
    private static final Map<String, Run> TESTS = new LinkedHashMap<>();
    private static final Calls SERVICE = new Calls();
    private static Link link;

    private interface Run {
        void run() throws Exception;
    }

    private static void test(String name, Run run) {
        TESTS.put(name, run);
    }

    private static void check(boolean holds) {
        if (!holds) {
            throw new AssertionError();
        }
    }

    private static void same(Object expected, Object given) {
        if (!expected.equals(given)) {
            throw new AssertionError("expected " + expected + ", got " + given);
        }
    }

    private static void opens() throws JSONException {
        link = new Link();
        Calls.watch(SERVICE);
        Calls.linked(link);
        Store.INSTANCE.up = link;
    }

    private static void link() throws JSONException {
        opens();
        Calls.listRead(link);
    }

    private static void unlink() {
        Store.INSTANCE.up = null;
        link.isUp = false;
        Calls.unlinked(link);
    }

    private static Object answered(JSONObject result) {
        Object reason = result.opt("reason");
        return reason == null ? result.opt("outcome") : reason;
    }

    private static Object dial(String request) throws JSONException {
        return answered(Calls.dial(SERVICE, "d", NUMBER, request));
    }

    private static Object end(Object call) throws JSONException {
        Object answer = answered(Calls.end("e", (String) call));
        Handler.pass(0);
        return answer;
    }

    private static Call adds(Call call, int state) {
        call.state = state;
        Telecom.service = SERVICE;
        Telecom.add(call);
        Handler.pass(0);
        return call;
    }

    private static Call dialed(int state) {
        return adds(new Call(), state);
    }

    private static Call dialed() {
        return dialed(Call.STATE_DIALING);
    }

    private static Call rings() {
        Call call = new Call();
        call.getDetails().direction = Call.Details.DIRECTION_INCOMING;
        return adds(call, Call.STATE_RINGING);
    }

    private static void becomes(Call call, int state) {
        Telecom.become(call, state);
        Handler.pass(0);
    }

    private static void fails(String question, RuntimeException failure) {
        Telecom.whenAsked = () -> {
            for (StackTraceElement at : new Throwable().getStackTrace()) {
                if (at.getMethodName().equals(question)) {
                    throw failure;
                }
            }
        };
    }

    private static List<JSONObject> told() {
        List<JSONObject> calls = new ArrayList<>();
        for (JSONObject line : link.sent) {
            if ("call".equals(line.opt("type"))) {
                calls.add(line);
            }
        }
        return calls;
    }

    private static List<Object> told(String field) {
        List<Object> values = new ArrayList<>();
        for (JSONObject line : told()) {
            values.add(line.opt(field));
        }
        return values;
    }

    private static JSONObject last() {
        return told().get(told().size() - 1);
    }

    private static List<Object> listed() {
        for (JSONObject line : link.sent) {
            if ("calls".equals(line.opt("type"))) {
                return ((JSONArray) line.opt("calls")).values;
            }
        }
        throw new AssertionError();
    }

    static {
        test("the first outgoing call after a dial carries its request, whatever its number", () -> {
            link();
            same("executed", dial(REQUEST));
            Call call = new Call();
            call.getDetails().handle = Uri.fromParts("tel", "+1 555 0999", null);
            adds(call, Call.STATE_CONNECTING);
            same(REQUEST, last().opt("request"));
            same("dialing", last().opt("state"));
        });
        test("a dial names no call that rings and no call of an app", () -> {
            link();
            same("executed", dial(REQUEST));
            Call ringing = rings();
            check(last().opt("request") == null);
            becomes(ringing, Call.STATE_DISCONNECTED);
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_DIALING);
            check(last().opt("request") == null);
            dialed();
            same(REQUEST, last().opt("request"));
        });
        test("a dial names one call, and the next one can be ended all the same", () -> {
            link();
            same("executed", dial(REQUEST));
            Call first = dialed();
            Call second = dialed();
            check(last().opt("request") == null);
            same(true, last().opt("dialed"));
            same("executed", end(last().opt("call")));
            check(second.ends == 1 && first.ends == 0);
        });
        test("a dial that Android refused names no call", () -> {
            link();
            Telecom.refuses = true;
            same("refused by Android", dial(REQUEST));
            dialed();
            check(last().opt("request") == null);
        });
        test("the companion dials beside no call, also not one that rings or one of an app", () -> {
            link();
            Call ringing = rings();
            same("busy", dial(REQUEST));
            becomes(ringing, Call.STATE_DISCONNECTED);
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_ACTIVE);
            same("busy", dial(REQUEST));
            becomes(app, Call.STATE_DISCONNECTED);
            same("executed", dial(REQUEST));
        });
        test("a call that shows long after its dial has its request", () -> {
            link();
            same("executed", dial(REQUEST));
            Handler.pass(600000);
            dialed();
            same(REQUEST, last().opt("request"));
        });

        test("the grace time ends every phone call that is on, whoever began it", () -> {
            link();
            Call hand = dialed();
            Call touched = rings();
            becomes(touched, Call.STATE_ACTIVE);
            Call answered = rings();
            same("executed", answered(Calls.answer("a", (String) last().opt("call"))));
            unlink();
            Handler.pass(GRACE - 1);
            check(hand.ends == 0 && touched.ends == 0 && answered.ends == 0);
            Handler.pass(1);
            check(hand.ends == 1 && touched.ends == 1 && answered.ends == 1);
            link();
            same(Arrays.asList("link", "link", "link"), told("cause"));
        });
        test("a call that rings is left to ring without a link, and ends once it is active", () -> {
            link();
            Call call = rings();
            unlink();
            Handler.pass(GRACE * 2);
            check(call.ends == 0);
            becomes(call, Call.STATE_ACTIVE);
            check(call.ends == 1);
        });
        test("the call of an app outlives the grace time", () -> {
            link();
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_ACTIVE);
            unlink();
            Handler.pass(GRACE * 2);
            check(app.ends == 0);
            same("call of an app", end(((JSONObject) relisted().get(0)).opt("call")));
            unlink();
            becomes(app, Call.STATE_DISCONNECTED);
            link();
            check(told().isEmpty());
        });
        test("a call that shows after the grace time ends at once", () -> {
            link();
            unlink();
            Handler.pass(GRACE);
            check(dialed().ends == 1);
        });
        test("a link that comes back in the grace time keeps the call", () -> {
            link();
            Call call = dialed();
            unlink();
            Handler.pass(GRACE - 1);
            link();
            Handler.pass(GRACE * 2);
            check(call.ends == 0);
        });
        test("a link that comes back after the grace time in a sleep finds the call ended", () -> {
            AlarmManager.late = 22500;
            link();
            Call call = dialed();
            unlink();
            Handler.sleep(GRACE + 10000);
            check(call.ends == 0);
            link();
            check(call.ends == 1);
        });
        test("an alarm that is late delays no end on a phone that is awake", () -> {
            AlarmManager.late = 22500;
            link();
            Call call = dialed();
            unlink();
            Handler.pass(GRACE);
            check(call.ends == 1);
        });
        test("the list of a new link says whether an answer was taken", () -> {
            link();
            rings();
            Object call = last().opt("call");
            same(false, ((JSONObject) relisted().get(0)).opt("answered"));
            same("executed", answered(Calls.answer("a", (String) call)));
            same(true, ((JSONObject) relisted().get(0)).opt("answered"));
        });
        test("an alarm ends the call of a phone that sleeps", () -> {
            link();
            Call call = dialed();
            unlink();
            Handler.sleep(GRACE);
            check(call.ends == 1);
        });
        test("an alarm keeps the grace time of a call that has gone on for a minute", () -> {
            link();
            Call call = dialed(Call.STATE_ACTIVE);
            Handler.pass(60000);
            unlink();
            Handler.sleep(GRACE - 1);
            check(call.ends == 0);
            Handler.sleep(1);
            check(call.ends == 1);
        });
        test("a companion without a link counts the grace time from its start", () -> {
            Handler.pass(GRACE - 1000);
            Call call = dialed();
            Handler.pass(999);
            check(call.ends == 0);
            Handler.pass(1);
            check(call.ends == 1);
        });
        test("a late notice of an old link moves no deadline and starts none", () -> {
            link();
            Link old = link;
            Call call = dialed();
            link();
            Calls.unlinked(old);
            Handler.pass(GRACE);
            check(call.ends == 0);
            unlink();
            Handler.pass(GRACE - 1);
            Calls.unlinked(old);
            Calls.unlinked(link);
            Handler.pass(1);
            check(call.ends == 1);
        });

        test("an end waits until Android has the call at the modem", () -> {
            link();
            Call call = dialed(Call.STATE_CONNECTING);
            same("executed", end(last().opt("call")));
            check(call.ends == 0);
            becomes(call, Call.STATE_DIALING);
            check(call.ends == 1);
            check(Telecom.AT_THE_MODEM.isEmpty());
            same(Arrays.asList("dialing", "ended"), told("state"));
            same("host", last().opt("cause"));
        });
        test("an end of a call that never gets to the modem goes out after 5 s", () -> {
            link();
            Call call = dialed(Call.STATE_CONNECTING);
            end(last().opt("call"));
            Handler.pass(5000);
            check(call.ends == 1);
            same("ended", last().opt("state"));
        });
        test("an end is asked again until Android ends the call", () -> {
            link();
            Telecom.obeys = false;
            Call call = dialed();
            end(last().opt("call"));
            Handler.pass(10000);
            check(call.ends == 3);
            Telecom.obeys = true;
            Handler.pass(5000);
            check(call.ends == 4);
            Handler.pass(60000);
            check(call.ends == 4);
            same(Arrays.asList("dialing", "ended"), told("state"));
        });
        test("an end takes a call in every state", () -> {
            link();
            Call ringing = rings();
            same("executed", end(last().opt("call")));
            check(ringing.ends == 1 && ringing.rejects == 1);
            Call active = rings();
            becomes(active, Call.STATE_ACTIVE);
            same("executed", end(last().opt("call")));
            check(active.ends == 1 && active.rejects == 0);
            same("unknown call", end(last().opt("call")));
        });

        test("a call that is over at its first sight is told once, with its request", () -> {
            link();
            same("executed", dial(REQUEST));
            unlink();
            dialed(Call.STATE_DISCONNECTED);
            link();
            same(Arrays.asList("ended"), told("state"));
            same(REQUEST, last().opt("request"));
            check(listed().isEmpty());
            unlink();
            link();
            check(told().isEmpty());
        });
        test("a call that is over at its first sight is told at once on a link", () -> {
            link();
            same("executed", dial(REQUEST));
            dialed(Call.STATE_DISCONNECTED);
            same(Arrays.asList("ended"), told("state"));
        });

        test("a call that Android takes away ends, and comes back as another one", () -> {
            link();
            same("executed", dial(REQUEST));
            Call call = dialed();
            becomes(call, Call.STATE_ACTIVE);
            Object first = last().opt("call");
            SERVICE.onUnbind(null);
            Handler.pass(1000);
            same(first, last().opt("call"));
            same("ended", last().opt("state"));
            Telecom.giveBack();
            Handler.pass(60000);
            same("active", last().opt("state"));
            check(!first.equals(last().opt("call")));
            same("unknown call", end(first));
            same("executed", end(last().opt("call")));
            check(Telecom.CALLS.isEmpty());
        });
        test("a call that Android takes away and never gives back is ended", () -> {
            link();
            becomes(dialed(), Call.STATE_ACTIVE);
            SERVICE.onUnbind(null);
            Handler.pass(4000);
            check(Telecom.CALLS.size() == 1);
            same("busy", dial(REQUEST));
            Handler.pass(6000);
            check(Telecom.CALLS.isEmpty());
            same("executed", dial(REQUEST));
        });
        test("a call that Android did not name when it was asked is ended once it does", () -> {
            link();
            dialed(Call.STATE_CONNECTING);
            SERVICE.onUnbind(null);
            Handler.pass(60000);
            check(Telecom.CALLS.size() == 1);
            Telecom.become(Telecom.CALLS.get(0), Call.STATE_DIALING);
            Handler.pass(10000);
            check(Telecom.CALLS.isEmpty());
        });
        test("a call that a companion of before had is ended by the next one", () -> {
            Call call = new Call();
            call.state = Call.STATE_ACTIVE;
            Telecom.add(call);
            link();
            check(listed().isEmpty());
            same("busy", dial(REQUEST));
            Handler.pass(10000);
            check(Telecom.CALLS.isEmpty());
        });
        test("a companion that starts without a link ends the call of the one before", () -> {
            Call call = new Call();
            call.state = Call.STATE_ACTIVE;
            Telecom.add(call);
            Calls.begin(SERVICE);
            Handler.pass(10000);
            check(Telecom.CALLS.isEmpty());
        });
        test("a call that Android has not handed over yet is not lost", () -> {
            link();
            Handler.pass(4999);
            Call call = new Call();
            call.getDetails().direction = Call.Details.DIRECTION_INCOMING;
            call.state = Call.STATE_RINGING;
            Telecom.add(call);
            Handler.pass(1);
            Telecom.service = SERVICE;
            Telecom.giveBack();
            Handler.pass(60000);
            check(call.ends == 0);
        });
        test("the call of an app that the companion does not list is left alone", () -> {
            Call app = new Call();
            app.getDetails().selfManaged = true;
            app.state = Call.STATE_ACTIVE;
            Telecom.add(app);
            link();
            Handler.pass(60000);
            check(app.ends == 0);
        });
        test("a companion that may end no lost call goes on", () -> {
            Telecom.mayEnd = false;
            link();
            dialed();
            SERVICE.onUnbind(null);
            Handler.pass(60000);
            check(!Telecom.CALLS.isEmpty());
        });
        test("a lost call on hold ends once the call of an app in front of it is over", () -> {
            Call lost = new Call();
            lost.state = Call.STATE_HOLDING;
            Telecom.add(lost);
            link();
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_ACTIVE);
            Handler.pass(20000);
            check(lost.ends == 0 && app.ends == 0);
            becomes(app, Call.STATE_DISCONNECTED);
            Handler.pass(10000);
            check(Telecom.CALLS.isEmpty());
        });
        test("a lost call in front of the call of an app ends while that one goes on", () -> {
            Call lost = new Call();
            lost.state = Call.STATE_ACTIVE;
            Telecom.add(lost);
            link();
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_HOLDING);
            Handler.pass(10000);
            check(Telecom.CALLS.equals(Arrays.asList(app)) && app.ends == 0);
        });
        test("an alarm ends a lost call on a phone that sleeps", () -> {
            Call call = new Call();
            call.state = Call.STATE_ACTIVE;
            Telecom.add(call);
            Calls.begin(SERVICE);
            Telecom.obeys = false;
            Handler.sleep(30000);
            check(call.ends == 5 && !Telecom.CALLS.isEmpty());
            Telecom.obeys = true;
            Handler.sleep(5000);
            check(Telecom.CALLS.isEmpty());
        });
        test("an alarm ends a call that Android took away on a phone that sleeps", () -> {
            link();
            becomes(dialed(), Call.STATE_ACTIVE);
            Handler.pass(60000);
            SERVICE.onUnbind(null);
            Handler.pass(0);
            Handler.sleep(10000);
            check(Telecom.CALLS.isEmpty());
        });
        test("no alarm wakes a phone without a call", () -> {
            link();
            becomes(dialed(), Call.STATE_DISCONNECTED);
            Handler.pass(60000);
            check(AlarmManager.next() == Long.MAX_VALUE);
        });

        test("a call that comes back while it is disconnected is listed and ended until it is gone", () -> {
            link();
            Call call = dialed(Call.STATE_ACTIVE);
            Telecom.obeys = false;
            end(last().opt("call"));
            SERVICE.onUnbind(null);
            Handler.pass(1);
            Telecom.giveBack();
            Object back = last().opt("call");
            same(back, ((JSONObject) relisted().get(0)).opt("call"));
            Call same = Telecom.CALLS.get(0);
            Handler.pass(5000);
            check(same.ends == 1);
            same("executed", end(back));
            check(same.ends == 2);
            Telecom.obeys = true;
            Handler.pass(5000);
            check(Telecom.CALLS.isEmpty());
            same("ended", last().opt("state"));
        });
        test("a call in a state that the companion has no name for is listed and can be ended", () -> {
            link();
            Call call = new Call();
            call.getDetails().direction = Call.Details.DIRECTION_INCOMING;
            adds(call, Call.STATE_AUDIO_PROCESSING);
            same("active", ((JSONObject) relisted().get(0)).opt("state"));
            same("executed", end(((JSONObject) listed().get(0)).opt("call")));
            check(call.ends == 1);
        });

        test("a link whose owner never reads the list does not renew the grace time", () -> {
            link();
            Call call = dialed(Call.STATE_ACTIVE);
            for (int n = 0; n < 4; n++) {
                unlink();
                Handler.pass(6000);
                opens();
                Handler.pass(1000);
            }
            check(call.ends == 0);
            Handler.pass(2000);
            check(call.ends == 1);
        });
        test("the word of an owner whose link is gone does not count", () -> {
            link();
            Call call = dialed(Call.STATE_ACTIVE);
            unlink();
            Calls.listRead(link);
            Handler.pass(GRACE);
            check(call.ends == 1);
        });
        test("an end is told on each link until an owner has read the list", () -> {
            link();
            unlink();
            dialed(Call.STATE_DISCONNECTED);
            opens();
            dialed(Call.STATE_DISCONNECTED);
            unlink();
            link();
            same(Arrays.asList("ended", "ended"), told("state"));
            unlink();
            link();
            check(told().isEmpty());
        });
        test("the companion keeps the last sixteen ends without a link", () -> {
            link();
            unlink();
            for (int n = 0; n < 17; n++) {
                Call call = new Call();
                call.getDetails().handle = Uri.fromParts("tel", "" + (100 + n), null);
                adds(call, Call.STATE_DISCONNECTED);
            }
            link();
            same(16, told().size());
            same("101", told().get(0).opt("number"));
            same("116", last().opt("number"));
        });

        test("the end of one call does not put off the end of another", () -> {
            link();
            Telecom.obeys = false;
            Call connects = dialed(Call.STATE_CONNECTING);
            end(last().opt("call"));
            Handler.pass(4000);
            Call rings = rings();
            end(last().opt("call"));
            Handler.pass(1000);
            check(connects.ends == 1 && rings.ends == 1);
            Handler.pass(4000);
            check(rings.ends == 2);
        });
        test("an end that is asked for again puts off no end", () -> {
            link();
            Call call = dialed(Call.STATE_CONNECTING);
            Object id = last().opt("call");
            end(id);
            Handler.pass(4000);
            end(id);
            Handler.pass(1000);
            check(call.ends == 1);
        });
        test("an alarm repeats an end on a phone that sleeps", () -> {
            link();
            Call call = dialed(Call.STATE_ACTIVE);
            Telecom.obeys = false;
            end(last().opt("call"));
            unlink();
            Telecom.obeys = true;
            Handler.sleep(5000);
            check(call.ends == 2 && Telecom.CALLS.isEmpty());
        });

        test("the companion asks Android nothing while it holds its lock", () -> {
            int[] asked = {0};
            Telecom.whenAsked = () -> {
                asked[0]++;
                check(!Thread.holdsLock(Store.INSTANCE));
            };
            link();
            same("executed", dial(REQUEST));
            Call call = dialed();
            becomes(call, Call.STATE_ACTIVE);
            becomes(call, Call.STATE_HOLDING);
            Calls.modeChanged();
            SERVICE.onUnbind(null);
            Handler.pass(60000);
            check(Telecom.CALLS.isEmpty() && asked[0] > 0);
        });

        test("a call of an account without a SIM is the call of an app", () -> {
            link();
            same("executed", dial(REQUEST));
            Call app = new Call();
            app.getDetails().account = new PhoneAccountHandle();
            adds(app, Call.STATE_ACTIVE);
            same(true, last().opt("app"));
            check(last().opt("request") == null);
            same("call of an app", end(last().opt("call")));
            unlink();
            Handler.pass(GRACE * 2);
            check(app.ends == 0);
        });
        test("a call whose account Android does not name is the SIM's", () -> {
            link();
            Call call = new Call();
            call.getDetails().account = null;
            adds(call, Call.STATE_SELECT_PHONE_ACCOUNT);
            same(false, last().opt("app"));
            same("executed", end(last().opt("call")));
        });

        test("a call is the SIM's when Android refuses to describe its account", () -> {
            link();
            fails("getPhoneAccount", new SecurityException());
            rings();
            same(false, last().opt("app"));
        });

        test("the companion answers no call of an app and none that does not ring", () -> {
            link();
            Call app = new Call();
            app.getDetails().selfManaged = true;
            adds(app, Call.STATE_RINGING);
            same("call of an app", answered(Calls.answer("a", (String) last().opt("call"))));
            becomes(app, Call.STATE_DISCONNECTED);
            dialed(Call.STATE_ACTIVE);
            same("not ringing", answered(Calls.answer("a", (String) last().opt("call"))));
        });
        test("the companion dials no emergency number", () -> {
            link();
            same("emergency number", answered(Calls.dial(SERVICE, "d", TelephonyManager.EMERGENCY, REQUEST)));
        });

        test("a dial goes out over the SIM, also when the default account is an app's", () -> {
            link();
            PhoneAccountHandle app = new PhoneAccountHandle();
            Telecom.ACCOUNTS.add(app);
            Telecom.chosen = app;
            same("executed", dial(REQUEST));
            same(PhoneAccountHandle.SIM, Telecom.dialedOver);
        });
        test("a dial with two SIMs goes out over the default one for calls", () -> {
            link();
            Telecom.ACCOUNTS.add(PhoneAccountHandle.SECOND_SIM);
            Telecom.chosen = PhoneAccountHandle.SECOND_SIM;
            same("executed", dial(REQUEST));
            same(PhoneAccountHandle.SECOND_SIM, Telecom.dialedOver);
        });
        test("a dial with two SIMs and no default one for calls is refused", () -> {
            link();
            Telecom.ACCOUNTS.add(PhoneAccountHandle.SECOND_SIM);
            same("no default SIM for calls", dial(REQUEST));
            PhoneAccountHandle app = new PhoneAccountHandle();
            Telecom.ACCOUNTS.add(app);
            Telecom.chosen = app;
            same("no default SIM for calls", dial(REQUEST));
            check(Telecom.dialedOver == null);
            dialed();
            check(last().opt("request") == null);
        });
        test("a dial without a SIM is refused, also when an app could take it", () -> {
            link();
            Telecom.ACCOUNTS.clear();
            same("no SIM", dial(REQUEST));
            Telecom.ACCOUNTS.add(new PhoneAccountHandle());
            same("no SIM", dial(REQUEST));
        });

        test("a dial that Android fails in any way is refused and names no call", () -> {
            link();
            for (String question : Arrays.asList("getCallCapablePhoneAccounts", "placeCall")) {
                fails(question, new IllegalStateException());
                same("refused by Android", dial(REQUEST));
            }
            Telecom.whenAsked = () -> {};
            dialed();
            check(last().opt("request") == null);
        });

        test("lines come whole however the bytes are cut", () -> {
            for (int read : new int[] {1, 2, 7, 100000}) {
                LineReader lines = lines("하나\n\n" + "x".repeat(70000) + "\nhalf", 70000, read);
                same("하나", lines.next());
                same("", lines.next());
                same("x".repeat(70000), lines.next());
                check(lines.next() == null);
            }
        });

        test("a line beyond the limit ends the link", () -> {
            for (int read : new int[] {1, 100000}) {
                LineReader lines = lines("abc\nabcd\n", 3, read);
                same("abc", lines.next());
                try {
                    lines.next();
                } catch (IOException e) {
                    continue;
                }
                throw new AssertionError();
            }
        });

        test("a file is fetched once with the read that brings its last byte, in any order", () -> {
            long[][][] orders = {
                {{0, 10}},
                {{0, 4}, {4, 10}},
                {{8, 10}, {0, 4}, {2, 8}},
                {{6, 8}, {2, 4}, {8, 10}, {4, 6}, {0, 2}},
                {{0, 6}, {0, 6}, {5, 12}},
            };
            for (long[][] order : orders) {
                Fetched file = new Fetched(10);
                for (int i = 0; i < order.length; i++) {
                    same(i == order.length - 1, file.completes(order[i][0], order[i][1]));
                }
                check(!file.completes(0, 10));
            }
        });

        test("a file that lacks a byte is not fetched", () -> {
            Fetched file = new Fetched(10);
            check(!file.completes(0, 9));
            check(!file.completes(1, 10 - 1));
            check(!new Fetched(10).completes(1, 10));
            check(!new Fetched(10).completes(10, 10));
        });

        test("the tone of a phone call that ends is no call of an app, and a voice that goes on is", () -> {
            for (int ending : new int[] {Call.STATE_DISCONNECTING, Call.STATE_DISCONNECTED}) {
                Handler.pass(60000);
                link();
                Call call = dialed(Call.STATE_ACTIVE);
                becomes(call, ending);
                Apps.plays = true;
                Calls.look();
                same(false, told("app").contains(true));
                if (ending == Call.STATE_DISCONNECTING) {
                    becomes(call, Call.STATE_DISCONNECTED);
                }
                same(false, told("app").contains(true));
                Handler.pass(Apps.SETTLED_MS);
                Calls.look();
                same(true, last().opt("app"));
                Apps.plays = false;
                Calls.look();
            }
        });

        test("a companion that is no dialer goes on and dials nothing", () -> {
            Telecom.isDialer = false;
            link();
            Handler.pass(60000);
            same("no permission", dial(REQUEST));
        });
    }

    private static LineReader lines(String sent, int longest, int read) {
        byte[] bytes = sent.getBytes(StandardCharsets.UTF_8);
        InputStream in = new ByteArrayInputStream(bytes) {
            @Override
            public synchronized int read(byte[] into, int at, int length) {
                return super.read(into, at, Math.min(length, read));
            }
        };
        return new LineReader(in, longest);
    }

    private static List<Object> relisted() throws JSONException {
        link();
        return listed();
    }

    public static void run(String name) throws Exception {
        TESTS.get(name).run();
    }

    public static void main(String[] args) throws Exception {
        URL[] classes = {Tests.class.getProtectionDomain().getCodeSource().getLocation()};
        int failed = 0;
        for (String name : TESTS.keySet()) {
            try (URLClassLoader started = new URLClassLoader(classes, ClassLoader.getPlatformClassLoader())) {
                started.loadClass(Tests.class.getName())
                        .getMethod("run", String.class)
                        .invoke(null, name);
                System.out.println("ok   " + name);
            } catch (ReflectiveOperationException e) {
                failed++;
                System.out.println("FAIL " + name);
                e.getCause().printStackTrace(System.out);
            }
        }
        System.out.println(TESTS.size() + " tests, " + failed + " failed");
        if (failed > 0) {
            System.exit(1);
        }
    }
}
