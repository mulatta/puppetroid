import sys

from fakeowner import APP

from puppetroid.adapter.chat.cli import main

raise SystemExit(main(APP, sys.argv[1:]))
