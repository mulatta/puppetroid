module by_request_alone {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set(),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = false,
  ).* from "./screen_apps"

  run anotherAppInFrontIsTouchedAndShownTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("messenger"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(asks)
      .then(touches)
      .then(shows)
      .expect(not(touchesOnlyWhatItAskedFor) and not(showsOnlyWhatItAskedFor))
}

module once_at_the_start {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "show"),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = false,
  ).* from "./screen_apps"

  run anAppThatComesWithinTheOpIsTouchedTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("notes"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(phoneMoves("messenger"))
      .then(asks)
      .then(touches)
      .expect(not(touchesOnlyWhatItAskedFor))
}

module no_question_after_a_write {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "touch"),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = false,
  ).* from "./screen_apps"

  run aWriteThatLedAwayShowsTheOtherAppTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("notes"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(asks)
      .then(touches)
      .then(phoneMoves("messenger"))
      .then(shows)
      .expect(touchesOnlyWhatItAskedFor and not(showsOnlyWhatItAskedFor))
}

module list_of_the_request {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "touch", "show"),
    LIST_OF_NOW = false,
    MOVES_IN_BETWEEN = false,
  ).* from "./screen_apps"

  run anAppThatLeftTheListIsTouchedTest =
    init
      .then(reload(Set("notes", "messenger")))
      .then(phoneMoves("messenger"))
      .then(request(true))
      .then(reload(Set("notes")))
      .then(asks)
      .then(looks)
      .then(asks)
      .then(touches)
      .expect(not(touchesOnlyWhatItAskedFor))
}

module the_moment_in_between {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "touch", "show"),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = true,
  ).* from "./screen_apps"

  run anAppThatComesAfterTheQuestionIsTouchedTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("notes"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(asks)
      .then(phoneMoves("messenger"))
      .then(touches)
      .then(phoneMoves("messenger"))
      .then(shows)
      .expect(not(touchesOnlyWhatItAskedFor) and showsOnlyWhatItAskedFor)
}

module as_coded {
  import screen_apps(
    APPS = Set("notes", "shop", "messenger"),
    ASKED = Set("look", "touch", "show"),
    LIST_OF_NOW = true,
    MOVES_IN_BETWEEN = false,
  ).* from "./screen_apps"

  run aWriteThatLedAwayIsDoneAndHiddenTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("notes"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(asks)
      .then(touches)
      .then(phoneMoves("messenger"))
      .then(shows)
      .expect(told == "done and hidden" and touchesOnlyWhatItAskedFor and showsOnlyWhatItAskedFor)

  run anAppThatComesWithinTheOpIsNotTouchedTest =
    init
      .then(reload(Set("notes")))
      .then(phoneMoves("notes"))
      .then(request(true))
      .then(asks)
      .then(looks)
      .then(phoneMoves("messenger"))
      .then(asks)
      .expect(op.stage == "show" and told == "refused" and touchesOnlyWhatItAskedFor)
}
