import sys

from invented import APP, TEXTS_ONLY

from puppetroid.adapter.chat import cli, notification

notification.LOOK_S = 7

raise SystemExit(cli.main(TEXTS_ONLY, sys.argv[1:], APP))
