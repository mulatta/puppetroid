# Plan: the companion and the notification contract

At the end, an adapter receives the notifications of one phone through
`owner.sock` and replies to them, without root and without the screen. This is
step 4a of [the build order](design.md#build-order). Read
[the companion](design.md#the-companion) and [the contract](design.md#the-socket)
first. No adapter is part of this plan. A test adapter and a test app stand in
for them.

## Order

| ID | Change | Depends on |
| --- | --- | --- |
| C1 | Companion app and test app | |
| C2 | Owner: companion link and notification ops | C1 |

## C1: companion app and test app

Files: `companion/`, `nix/companion.nix`, `flake.nix`.

- [x] Build the APK from Java with `aapt2`, `javac`, and `d8`, without Gradle, on
      `x86_64-linux` and `aarch64-darwin`.
- [x] Decide where the signing key lives. Android refuses an update that another
      key signed, so every build must use the same key. The build stays
      unsigned, and the host signs it at start with a key from two files that a
      secret manager writes. See
      [the companion's signing key](design.md#the-companions-signing-key).
- [x] Implement the listener, the queue, the reply action, and the token receiver.
- [x] Build a test app that posts a `MessagingStyle` notification with a reply
      action and shows the text that it receives.
- [x] Find out first whether an ordinary app can connect to a `localabstract`
      socket of `adb reverse`. If it cannot, use `tcp` on the phone's loopback
      address.
- [ ] Unit: none. The emulator checks cover the app.
- [x] Live, on an emulator with a netcat listener as the host: a Korean
      notification arrives, and a Korean reply reaches the test app.
- [ ] Performance: none. C2 measures the whole link.

## C2: owner

Files: `src/puppetroid/socket.py`, `src/puppetroid/companion.py`,
`src/puppetroid/owner.py`, `src/puppetroid/model.py`, `src/puppetroid/config.py`,
`nix/module.nix`, `nix/notifications-test.nix`.

- [x] Add the `notifications` device option, with the companion's APK and the
      notification listener as declared state.
- [x] Serve `hello`, `device.wait_ready`, `health.report`, and the three
      notification ops on `owner.sock`.
- [x] Open the link when the phone connects, and open it again after the cable, the
      adb server, or the companion goes away.
- [x] Unit: a wrong token, an unknown message, and a line above the size limit
      close the link. A link that breaks after `reply` gives `unknown`. An `ack`
      reaches the companion only after the adapter sent one.
- [x] Live, in the VM with the emulator: a test adapter receives a notification and
      replies. After the adapter restarts, it receives the notifications that it
      did not acknowledge.
- [x] Live, in the VM: someone removes the listener permission on the phone, and
      the next scheduled run restores it.
- [x] Performance: time from post to the adapter for 100 notifications, one every
      200 ms. No baseline exists. Fail when one is missing or the 95th percentile
      is above 1 second.

The flake check `notifications` holds the three live items. It installs the
test app `companion-test` from C1 through the test adapter's `requires`, posts
its notification with
`am broadcast --include-stopped-packages -n puppetroid.testapp/.Post`, and reads
the reply text that the app logs under the logcat tag `PuppetroidTestApp`.

The other notifications of the check come from `cmd notification post`, as
`com.android.shell`. Android lets a package update one notification at most 5
times a second and keep at most 50 at once, so the performance run updates one
notification 100 times. Above that rate Android drops an update before any
listener sees it, so the rate limit loses notifications and adds no delay. Most
of the time from post to adapter is Android's own: the notification service
holds a notification about 200 ms for its assistant, `android.ext.services`,
before listeners get it.

