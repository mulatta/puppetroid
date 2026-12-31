package puppetroid.uiautomator;

import com.github.uiautomator2.stub.AutomatorServiceImpl;

final class PhoneServiceImpl extends AutomatorServiceImpl implements PhoneService {
    @Override
    public Front front() {
        return new Front();
    }

    @Override
    public Capture capture(int longest, int most) throws ReflectiveOperationException {
        return new Capture(longest, most);
    }
}
