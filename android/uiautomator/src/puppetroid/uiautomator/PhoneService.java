package puppetroid.uiautomator;

import com.github.uiautomator2.stub.AutomatorService;

public interface PhoneService extends AutomatorService {
    Front front();

    Capture capture(int longest, int most) throws ReflectiveOperationException;
}
