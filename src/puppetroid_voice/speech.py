from dataclasses import dataclass

KNOWN = 1000


class WrongSpeech(ValueError):
    def __init__(self, what: str, context_id: str | None = None) -> None:
        super().__init__(what)
        self.context_id = context_id


@dataclass(eq=False, slots=True)
class Context:
    name: str
    kept: bool
    began: int
    rate: int | None = None
    ended: bool = False
    cut: bool = False
    made: int = 0
    ahead: int = 0
    sent: int = 0
    heard: int = 0

    @property
    def done(self) -> bool:
        return self.cut or (self.ended and self.heard == self.made)


class Contexts:
    def __init__(self) -> None:
        self._known: dict[str, Context] = {}
        self._last: Context | None = None
        self._cut_at = self._passed = -1

    @property
    def open(self) -> Context | None:
        last = self._last
        return None if last is None or last.ended or last.cut else last

    @property
    def lag(self) -> bool:
        return self._passed < self._cut_at

    @property
    def ahead(self) -> int:
        return sum(one.ahead for one in self._known.values() if not one.cut)

    def of(self, name: str | None) -> Context | None:
        return None if name is None else self._known.get(name)

    def begin(self, name: str | None, kept: bool, at: int) -> Context | None:
        if not name:
            raise WrongSpeech("speech has no name")
        if name in self._known:
            raise WrongSpeech("a context began twice", name)
        self._forget()
        context = self._known[name] = Context(name, kept, at)
        context.cut = not kept and (self.lag or at < self._cut_at)
        if context.cut:
            return None
        if self.open is not None:
            raise WrongSpeech("a context began before the last one ended", name)
        self._last = context
        return context

    def sound(self, name: str | None, kept: bool, rate: int) -> Context | None:
        context = self._begun(name)
        if context.ended or context.cut:
            return None
        self._agrees(context, kept)
        if context.rate not in (None, rate):
            raise WrongSpeech("a context changed its rate", name)
        context.rate = rate
        return context

    def end(self, name: str | None, kept: bool) -> Context | None:
        context = self._begun(name)
        if context.cut:
            return None
        if context.ended:
            raise WrongSpeech("a context ended twice", name)
        self._agrees(context, kept)
        context.ended = True
        return context

    def cut(self, at: int) -> list[Context] | None:
        if at <= self._cut_at:
            return None
        self._cut_at = at
        cut = [one for one in self._known.values() if not (one.kept or one.done)]
        for context in cut:
            context.cut = True
        return cut

    def passes(self, at: int) -> None:
        self._passed = max(self._passed, at)

    def _begun(self, name: str | None) -> Context:
        if not name:
            raise WrongSpeech("speech has no name")
        context = self._known.get(name)
        if context is None:
            raise WrongSpeech("speech came of a context that has not begun", name)
        return context

    def _agrees(self, context: Context, kept: bool) -> None:
        if context.kept is not kept:
            raise WrongSpeech("a context may be cut in part", context.name)

    def _forget(self) -> None:
        if len(self._known) >= KNOWN:
            for name, one in self._known.items():
                if one.done:
                    del self._known[name]
                    break
