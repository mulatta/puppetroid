from typing import NamedTuple


class Text(NamedTuple):
    names: tuple[str, ...]
    default: str


TEXTS = {
    "call_place": Text(
        (),
        "Make an outbound voice phone call and talk with the person. It speaks and"
        " listens by itself, so it can converse over the phone: ask a shop for its"
        " opening hours, make or change a restaurant reservation, or settle something"
        " with an office. The call goes out when the person in this chat confirms it,"
        " and its result comes back into this chat when it is over. When you do not"
        " know the number, find it or ask first.",
    ),
    "purpose": Text(
        (),
        "What the person in this chat asked for, and nothing more. The side that talks"
        " on the phone reads this text alone, so write down every fact that they gave:"
        " the task, the date, the time, the number of people, the names, how to reach"
        " them, and which other terms they accept. Add no task, condition, manner of"
        " speaking or introduction that they did not ask for, and do not add that the"
        " caller is an AI. When something that the call needs is missing, ask in this"
        " chat before you call. Write it in the language of the call, because the"
        " person who confirms the call reads it too.",
    ),
    "first": Text(
        (),
        "The first words on the phone. They are spoken as they are, after the other"
        " person's hello or after a short silence. Write one or two short sentences in"
        " the language of the call: a greeting, for whom you call, and why.",
    ),
    "call_end": Text(
        (),
        "Hang up this call. What you wrote before is still spoken first.",
    ),
    "brief": Text(
        ("number", "purpose", "first"),
        "You are on the phone. You called {number}. Purpose: {purpose}\n"
        "Your first words were already spoken when the other person picked up:"
        ' "{first}" Do not greet or introduce yourself again.\n'
        "Speak the language of the purpose, and politely. What you write is spoken as"
        " it is, so write one or two sentences at a time, the way people talk, with no"
        " lists and no marks.\n"
        "Make up nothing that the purpose does not say. When you cannot decide"
        " something, say that you will check and call again.\n"
        "Before you hang up, repeat once what was agreed.\n"
        "When the purpose is settled or you can do no more, call call_end. The goodbye"
        " is spoken for you, so do not write one.",
    ),
    "heard": Text(
        ("heard",),
        '[Your answer was cut off. The other person heard only this much: "{heard}"]',
    ),
    "result": Text(
        ("number", "purpose", "why", "detail", "record"),
        "[Result of the call] Number: {number}. Purpose: {purpose}."
        " Why it ended: {why} {detail}\n"
        "What was said on the call, quoted:\n"
        "{record}\n"
        "Tell the person in this chat, in the language of this chat, what was settled"
        " and what is still open.",
    ),
}
