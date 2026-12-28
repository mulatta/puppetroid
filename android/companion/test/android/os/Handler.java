package android.os;

import android.app.AlarmManager;
import java.util.ArrayList;
import java.util.List;

public class Handler {
    private static final class Task {
        final Runnable work;
        final long at;

        Task(Runnable work, long at) {
            this.work = work;
            this.at = at;
        }
    }

    private static final List<Task> TASKS = new ArrayList<>();

    public Handler(Looper looper) {}

    public static void pass(long ms) {
        long until = SystemClock.elapsed + ms;
        for (long left = ms; left >= 0; left = until - SystemClock.elapsed) {
            Task task = next();
            long toTask = task == null ? Long.MAX_VALUE : Math.max(0, task.at - SystemClock.awake);
            long toAlarm = Math.max(0, AlarmManager.next() - SystemClock.elapsed);
            long step = Math.min(left, Math.min(toTask, toAlarm));
            SystemClock.awake += step;
            SystemClock.elapsed += step;
            if (step == toTask) {
                TASKS.remove(task);
                task.work.run();
            } else if (step == toAlarm) {
                AlarmManager.ring();
            } else {
                return;
            }
        }
    }

    public static void sleep(long ms) {
        long until = SystemClock.elapsed + ms;
        while (AlarmManager.next() <= until) {
            SystemClock.elapsed = Math.max(SystemClock.elapsed, AlarmManager.next());
            pass(0);
        }
        SystemClock.elapsed = until;
    }

    private static Task next() {
        Task next = null;
        for (Task task : TASKS) {
            if (next == null || task.at < next.at) {
                next = task;
            }
        }
        return next;
    }

    public boolean post(Runnable work) {
        return postDelayed(work, 0);
    }

    public boolean postDelayed(Runnable work, long delay) {
        TASKS.add(new Task(work, SystemClock.awake + Math.max(delay, 0)));
        return true;
    }

    public void removeCallbacks(Runnable work) {
        TASKS.removeIf(task -> task.work == work);
    }

    public boolean hasCallbacks(Runnable work) {
        return TASKS.stream().anyMatch(task -> task.work == work);
    }
}
