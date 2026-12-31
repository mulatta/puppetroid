import sys

from invented import APP, TEXTS_ONLY

from puppetroid.adapter.chat.cli import main

raise SystemExit(main(TEXTS_ONLY, sys.argv[1:], APP))
