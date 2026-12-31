import functools
import sys

from invented import TEXTS_ONLY, sharing

from puppetroid.adapter.chat import cli, notification, service
from puppetroid.adapter.chat.channel import Link

service.IDLE_S = 0.02
notification.LOOK_S = 1
notification.LOOK_AGAIN_S = 0.02
cli.Link = functools.partial(Link, retry_s=0.05)

raise SystemExit(cli.main(TEXTS_ONLY, sys.argv[1:], sharing))
