import sys

from fakeowner import APP

from puppetroid.adapter.conversation.cli import main

raise SystemExit(main(APP, sys.argv[1:]))
