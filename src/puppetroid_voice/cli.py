import argparse
import asyncio
import logging
import signal
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from puppetroid.call_client.line import Line, NotServed
from puppetroid_voice.agent import listening
from puppetroid_voice.brain import Vendors
from puppetroid_voice.desk import Desk
from puppetroid_voice.note import Note
from puppetroid_voice.phone import keeps_no_word, place, tells_no_word
from puppetroid_voice.trace import Stage
from puppetroid_voice.vendors import known

log = logging.getLogger(__name__)


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="puppetroid-voice",
        description="Carry the voice of an agent in the calls of the phone.",
    )
    root.add_argument(
        "--calls",
        required=True,
        metavar="URL",
        help="the address of the call service, such as http://127.0.0.1:8770",
    )
    root.add_argument(
        "--token-file",
        type=Path,
        required=True,
        metavar="PATH",
        help="the file that holds the token of the call service",
    )
    root.add_argument(
        "--socket",
        type=Path,
        required=True,
        metavar="PATH",
        help="the Unix socket on which the agent speaks to this program. Whoever may"
        " open it can place calls and hear them",
    )
    root.add_argument(
        "--state-dir",
        type=Path,
        metavar="PATH",
        help="the directory in which the program notes the number and the time of a"
        " call that rings, until the agent was told of it. Without it, a call that"
        " rang when the program died is told to nobody",
    )
    root.add_argument(
        "--openai-stt",
        metavar="URL",
        help="the address of a server that writes speech down through the API of"
        " OpenAI, such as vLLM with Qwen3-ASR at http://127.0.0.1:8000. Without it,"
        " the vendor openai does not hear",
    )
    root.add_argument(
        "--openai-tts",
        metavar="URL",
        help="the address of a server that speaks through the API of OpenAI, such as"
        " vLLM-Omni with Qwen3-TTS at http://127.0.0.1:8091. Without it, the vendor"
        " openai does not speak",
    )
    return root


async def serve(
    url: str,
    token: str,
    socket: Path,
    vendors: Vendors,
    took: Callable[[dict[Stage, float]], None] | None = None,
    state_dir: Path | None = None,
) -> None:
    loop, task = asyncio.get_running_loop(), asyncio.current_task()
    assert task is not None
    loop.set_exception_handler(tells_no_word)
    logging.getLogger("asyncio").addFilter(keeps_no_word)
    loop.add_signal_handler(signal.SIGTERM, task.cancel)
    async with Line(url, token) as line:
        desk = Desk(line, vendors, took, Note(state_dir))
        async with listening(desk, socket):
            log.info("the agent finds the program at %s", socket)
            await desk.run()


def main(
    argv: Sequence[str] | None = None,
    vendors: Vendors | None = None,
    took: Callable[[dict[Stage, float]], None] | None = None,
) -> int:
    asked = parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    logging.getLogger("puppetroid_voice").setLevel(logging.INFO)
    logging.getLogger("puppetroid").setLevel(logging.INFO)
    try:
        token = asked.token_file.read_text().strip()
    except OSError as no:
        print(f"{asked.token_file}: {no.strerror}", file=sys.stderr)
        return 1
    vendors = vendors or known(asked.openai_stt, asked.openai_tts)
    try:
        asyncio.run(
            serve(asked.calls, token, asked.socket, vendors, took, asked.state_dir)
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        log.info("stopped")
        return 0
    except BaseExceptionGroup as failures:
        for failure in failures.exceptions:
            if isinstance(failure, NotServed):
                log.error("the call service does not serve the token")
            else:
                log.error("the program ends: %s", place(failure))
    return 1


if __name__ == "__main__":
    sys.exit(main())
