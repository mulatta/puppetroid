import sys

from invented import TEXTS_ONLY, sharing

from puppetroid.adapter.chat.cli import main

raise SystemExit(main(TEXTS_ONLY, sys.argv[1:], sharing))
