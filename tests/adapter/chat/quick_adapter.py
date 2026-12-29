import functools
import sys

from invented import APP

from puppetroid.adapter.chat import cli, notification, service
from puppetroid.adapter.chat.channel import Link

service.IDLE_S = 0.02
notification.LOOK_S = 1.0
notification.LOOK_AGAIN_S = 0.02
cli.Link = functools.partial(Link, retry_s=0.05)

raise SystemExit(cli.main(APP, sys.argv[1:]))
