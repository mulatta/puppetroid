# Plan: the contract

At the end, an adapter in another repository receives the notifications of one
phone through `owner.sock`, replies to them, and reads and changes the screen
inside a lease, without root. C1 and C2 are step 4a of
[the build order](design.md#build-order), C3 to C6 are steps 6 to 9, and C5b
is step 8b. Read
[the contract](design.md#the-contract) first. No adapter is part of this plan.
A test adapter and a test app stand in for them.

## Order

| ID | Change | Depends on |
| --- | --- | --- |
| C1 | Companion app and test app | |
| C2 | Owner: companion link and notification ops | C1 |
| C3 | Owner: phone ops | Step 4b |
| C4 | Adapter users, protocol version, and the adapter package | C3 |
| C5 | Notification fields, removal, and actions without a text | C2 |
| C5b | Media of a message | C5 |
| C6 | Files and shares | C3, C5b |

C5 does not wait for C3. An adapter that only answers notifications needs C4
without its phone op checks, C5, and C5b for the pictures. Receiving a file
comes before sending one: C5b moves bytes from the phone to the host, and C6
sends them the other way in the same pieces.

## C1: companion app and test app

Files: `android/companion/`, `nix/packages/companion.nix`, `flake.nix`.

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
`src/puppetroid/owner.py`, `src/puppetroid/model.py`,
`src/puppetroid/config.py`, `nix/modules/default.nix`,
`nix/checks/vm/notifications.nix`.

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

## C3: phone ops

Files: `src/puppetroid/socket.py`, `src/puppetroid/owner.py`, a new
`src/puppetroid/phone.py`, `src/puppetroid/uiautomator.py`,
`src/puppetroid/adb.py`, `android/companion/testapp/`,
`nix/checks/vm/lease.nix`.

- [x] Resolve a selector before a write, so `no_match` and `ambiguous` come
      back before anything is tapped. The owner resolves it from one dump of
      the screen, and turns it into the server's selector only for
      `input.text`. See [Phone ops](design.md#phone-ops).
- [x] Serve `app.start`, `screen.read`, `screen.wait`, `input.tap`,
      `input.text`, `input.key`, and `input.swipe` on `owner.sock`, each inside
      a lease.
- [x] Give a write the outcome `unknown` when the server does not answer in
      time. The next op of the lease, or the end of the lease, stops that
      server.
- [x] Unit: a selector with no field is refused. Two matches without `index`
      give `ambiguous` with both nodes and no call that writes. A server that
      does not answer gives `unknown`.
- [x] Live, in the VM with the emulator: a test adapter starts the test app,
      types Korean text with `input.text`, taps a button by its resource ID,
      and `screen.wait` returns when the app shows the text.
- [x] Performance: the time of `screen.read` on the test app, 20 times. No
      baseline exists. Record the median, and fail above 2 seconds.

The flake check `lease` holds the live item and the performance item, and
prints the median. Its test adapter starts the test app `companion-test` with
`app.start` in each lease, because the end of a lease returns to the home
screen. Beside the live item the check covers a wait that times out, a tap
that `within` or `index` narrows to one of two buttons with the same text, a
long press, a text into one of three fields, a swipe that scrolls a line into
view, the back key, an `app.start` of a package that the phone lacks, and
every op without a lease.

## C4: adapter users, protocol version, and the adapter package

Files: `src/puppetroid/socket.py`, `src/puppetroid/config.py`, a new
`src/puppetroid/adapter/__init__.py`, `nix/modules/default.nix`,
`nix/packages/puppetroid.nix`, `flake.nix`.

- [x] Add the adapter option `user` and the group `puppetroid-adapters`, and give
      `owner.sock` to that group.
- [x] Accept a peer only when it is root, the owner's user, or the `user` of the
      adapter that its `hello` names.
- [x] Take `protocol` in `hello`, refuse an unknown one, and return the owner's.
- [x] Unit: a `hello` under another adapter's name is refused. A peer that is no
      adapter's user is refused before `hello`.
- [x] Live, in the VM: the test adapter runs as its own user and cannot open the
      adb server's socket.
- [x] Move the test adapter's client code into a module that imports nothing
      outside the standard library, and export it as
      `packages.puppetroid-adapter`.
- [x] Unit: the module refuses an owner whose `protocol` it does not know.
- [x] Live: the checks of C2 pass with a test adapter that is built outside
      the source tree and imports the package.
- [x] Live: the checks of C3 pass with it too.
- [x] Performance: none.

## C5: notification fields, removal, and actions without a text

Files: `android/companion/`, `src/puppetroid/companion.py`,
`src/puppetroid/socket.py`, `nix/checks/vm/notifications.nix`.

- [x] Send each message's own extras and the key of its sender, the ID of the
      conversation shortcut, and the number of messages removed for size.
- [x] Send `removed` when a notification goes away, with its reason.
- [x] Run an action that takes no text, and serve it as `notifications.act`.
- [x] Give the test app a notification that lists several messages with an ID
      each, an action without a text, and a way to cancel its notification.
- [x] Unit: a `removed` for a key that no adapter reads reaches no adapter.
      `notifications.act` on an action with an input is refused.
- [x] Live, in the VM: the test adapter tells two messages with the same text
      apart by their IDs, runs the action without a text, and gets `removed`
      when the test app cancels.
- [x] Performance: the check of C2 still passes with the larger events.

## C5b: media of a message

Files: `android/companion/`, a new `src/puppetroid/stream.py`,
`src/puppetroid/companion.py`, `src/puppetroid/owner.py`,
`src/puppetroid/socket.py`, `src/puppetroid/adapter/__init__.py`,
`src/puppetroid/config.py`, `nix/modules/default.nix`,
`nix/checks/vm/notifications.nix`.

- [x] Add the device options `media.maxFileBytes`, `media.maxTotalBytes`, and
      `media.maxAge`.
- [x] Define the `piece` message of the link, and join its pieces in the owner.
- [x] Read each message's content URI in the companion when the notification
      arrives, keep the file until the owner's `ack`, and send it ahead of the
      `posted` line.
- [x] Keep the bytes in the owner with the notification, within the limits, and
      say on the entry whether they are there.
- [x] Serve `notifications.media`, and read it from `puppetroid.adapter`.
- [x] Raise the link version to 3 and the companion's `versionCode` to 4. The
      socket protocol stays at 1, because an adapter written for it reads the
      new events unchanged.
- [x] Give the test app a content provider, a notification whose messages name
      its URIs, and an action that removes that notification.
- [x] Unit: an entry names its file or the reason for none. Pieces join into
      the bytes that were sent, and a wrong hash is `lost`. A link that breaks
      midway keeps nothing, and the file arrives whole on the next link. A file
      over the limit is `too_large`, the oldest past the total is `dropped`,
      and an old one is `expired`. `notifications.media` returns pieces that
      fit a line, and refuses another adapter's file and a file after its
      `ack`.
- [x] Live, on the emulator with the check's own host: the pieces precede the
      `posted` line, a file comes again after a link without an `ack`, and a
      provider that does not answer costs the notification its media only.
- [x] Live, in the VM: the test adapter runs the action that makes the test
      app remove the notification, and reads back the provider's bytes after
      the `removed` event. A message without a URI has a null `media`, and a
      URI with no file behind it says `unreadable`.
- [x] Performance: the time of 1 MiB from the post to the last byte at the
      adapter. No baseline exists. Record it, and fail above 5 seconds, the
      time after which the owner opens a new link.

The flake check `notifications` holds the VM items and prints the time, with
the time of a file of 4096 bytes beside it. The flake check `companion` holds
the emulator item.

## C6: files and shares

Files: `android/companion/`, `src/puppetroid/stream.py`,
`src/puppetroid/companion.py`, `src/puppetroid/socket.py`,
`src/puppetroid/owner.py`, `nix/checks/vm/lease.nix`.

- [ ] Send a file to the phone as the `piece` messages of C5b, join them in the
      companion, and keep the file in the companion's storage until the lease
      ends.
- [ ] Offer the file through a content provider of the companion that is not
      exported and grants read access per share.
- [ ] Add a screen to the companion that sends the share and closes, and start
      it from the owner with `am start`.
- [ ] Serve `files.put` and `share.send` inside a lease.
- [ ] Give the test app a conversation shortcut and a share target that shows
      the bytes it received.
- [ ] Unit: a piece after `last` is refused. A share without a lease is refused.
- [ ] Live, in the VM: the test adapter puts a file of 1 MiB and shares it, and
      the test app shows the same bytes. After the lease the file is gone.
- [ ] Performance: the time to put 1 MiB. No baseline exists. Record it, and
      fail above 10 seconds.
