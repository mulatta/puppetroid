module screen_apps {
  type App = str
  type Op = { stage: str, write: bool, allowed: Set[App], passed: bool }

  const APPS: Set[App]
  const ASKED: Set[str]
  const LIST_OF_NOW: bool
  const MOVES_IN_BETWEEN: bool

  pure val IDLE: Op = { stage: "idle", write: false, allowed: Set(), passed: false }

  var front: App
  var listed: Set[App]
  var op: Op
  var asked: { app: App, listed: bool }
  var touchedUnasked: bool
  var shownUnasked: bool
  var told: str

  pure val lists: Set[Set[App]] = APPS.powerset().exclude(Set(Set()))

  def passes: bool = if (LIST_OF_NOW) listed.contains(front) else op.allowed.contains(front)

  def found: { app: App, listed: bool } = { app: front, listed: listed.contains(front) }

  def isOf(answer: { app: App, listed: bool }): bool = answer.app == front and answer.listed

  action init = {
    nondet app = APPS.oneOf()
    nondet list = lists.oneOf()
    all {
      front' = app,
      listed' = list,
      op' = IDLE,
      asked' = { app: "", listed: false },
      touchedUnasked' = false,
      shownUnasked' = false,
      told' = "",
    }
  }

  action request(write: bool): bool = all {
    op.stage == "idle",
    op' = { stage: "look", write: write, allowed: listed, passed: false },
    told' = "",
    front' = front,
    listed' = listed,
    asked' = asked,
    touchedUnasked' = touchedUnasked,
    shownUnasked' = shownUnasked,
  }

  action asks: bool = all {
    op.stage.in(Set("look", "touch")),
    not(op.passed),
    if (not(ASKED.contains(op.stage))) all {
      op' = op.with("passed", true),
      asked' = asked,
      told' = told,
    } else all {
      asked' = found,
      op' = if (passes) op.with("passed", true) else if (op.write) op.with("stage", "show") else IDLE,
      told' = if (passes) told else "refused",
    },
    front' = front,
    listed' = listed,
    touchedUnasked' = touchedUnasked,
    shownUnasked' = shownUnasked,
  }

  action looks: bool = all {
    op.stage == "look",
    op.passed,
    op' = { ...op, stage: if (op.write) "touch" else "show", passed: false },
    front' = front,
    listed' = listed,
    asked' = asked,
    touchedUnasked' = touchedUnasked,
    shownUnasked' = shownUnasked,
    told' = told,
  }

  action touches: bool = {
    nondet led = APPS.oneOf()
    all {
      op.stage == "touch",
      op.passed,
      op' = { ...op, stage: "show", passed: false },
      touchedUnasked' = (touchedUnasked or not(isOf(asked))),
      told' = "done",
      front' = led,
      listed' = listed,
      asked' = asked,
      shownUnasked' = shownUnasked,
    }
  }

  action shows: bool = {
    val asksNow = ASKED.contains("show")
    val last = if (asksNow) found else asked
    val hides = asksNow and not(passes)
    all {
      op.stage == "show",
      op' = IDLE,
      asked' = last,
      shownUnasked' = (shownUnasked or not(hides) and not(isOf(last))),
      told' = if (hides) (if (told == "done") "done and hidden" else "refused") else "shown",
      front' = front,
      listed' = listed,
      touchedUnasked' = touchedUnasked,
    }
  }

  def undisturbed: bool = op.passed and not(MOVES_IN_BETWEEN)

  action phoneMoves(app: App): bool = all {
    not(undisturbed),
    front' = app,
    listed' = listed,
    op' = op,
    asked' = asked,
    touchedUnasked' = touchedUnasked,
    shownUnasked' = shownUnasked,
    told' = told,
  }

  action reload(list: Set[App]): bool = all {
    not(undisturbed),
    listed' = list,
    front' = front,
    op' = op,
    asked' = asked,
    touchedUnasked' = touchedUnasked,
    shownUnasked' = shownUnasked,
    told' = told,
  }

  action step: bool = {
    nondet write = Bool.oneOf()
    nondet app = APPS.oneOf()
    nondet list = lists.oneOf()
    any {
      request(write),
      asks,
      looks,
      touches,
      shows,
      phoneMoves(app),
      reload(list),
    }
  }

  val touchesOnlyWhatItAskedFor: bool = not(touchedUnasked)
  val showsOnlyWhatItAskedFor: bool = not(shownUnasked)

  val reachedAWriteThatLedAway: bool = told == "done and hidden"
  val reachedAnAppThatCameWithinAnOp: bool = and {
    op.stage == "show",
    op.write,
    told == "refused",
    asked.app != front,
  }
  val reachedAReloadWithinAnOp: bool = op.stage == "touch" and op.allowed != listed
  val reachedAnotherListedApp: bool = told == "shown" and op == IDLE and listed.size() > 1
}

module screen_apps_as_coded {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "touch", "show"),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = false,
  ).*
}
