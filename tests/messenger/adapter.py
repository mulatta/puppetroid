import sys

from fakeowner import APP

from puppetroid.messenger.cli import main

raise SystemExit(main(APP, sys.argv[1:]))
