import unittest
from collections.abc import Callable
from typing import Any

from fakepicture import BLOCKED, JPEG, TOP, front, shot
from fakescreen import PACKAGE

from puppetroid.adapter.nodes import Failed, Failure
from puppetroid.phone import Done, Unknown
from puppetroid.picture import Captured, Outside, Pixel, Taken, capture, point, tap
from puppetroid.reconcile import CommandFailed
from puppetroid.uiautomator import Unanswered

SHOP = "org.example.shop"
ON_PIN = Pixel(51, 102)
OTHERS = (
    front(windows=["1 40 90 360 700 notice"]),
    front(width=820, height=400, rotation=1),
    front(height=800),
    front(rotation=2),
)


class FakePhone:
    def __init__(self, **taken: Any):
        self.fronts = [front()]
        self.shot: Any = shot(**taken)
        self.calls: list[tuple[str, list[Any]]] = []
        self.clicked: Any = True
        self.during: Callable[[], None] = lambda: None

    def __call__(self, method: str, params: list[Any], timeout: float) -> Any:
        self.calls.append((method, params))
        match method:
            case "front":
                return self.fronts.pop(0) if len(self.fronts) > 1 else self.fronts[0]
            case "capture":
                self.during()
                return self.shot
            case "click":
                if isinstance(self.clicked, Exception):
                    raise self.clicked
                return self.clicked
        raise AssertionError(method)

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


class Pictured(unittest.TestCase):
    def setUp(self):
        self.apps = {PACKAGE}

    def allowed(self, package: str) -> bool:
        return package in self.apps

    def taken(self, phone: FakePhone) -> Taken:
        found = capture(phone, self.allowed)
        assert isinstance(found, Captured), found
        phone.calls.clear()
        return found.taken

    def tap(self, phone: FakePhone, taken: Taken) -> Any:
        return tap(phone, taken, point(taken, ON_PIN), self.allowed)


class Shots(Pictured):
    def test_a_capture_is_one_shot_between_two_looks_at_the_window(self):
        phone = FakePhone()
        found = capture(phone, self.allowed)
        assert isinstance(found, Captured), found
        self.assertEqual(found.jpeg, JPEG)
        self.assertEqual((found.taken.width, found.taken.height), (100, 200))
        self.assertEqual(found.taken.front.package, PACKAGE)
        self.assertEqual(phone.methods(), ["front", "capture", "front"])

    def test_no_shot_is_taken_of_an_app_that_the_host_names_not(self):
        phone = FakePhone()
        phone.fronts = [front(package=SHOP)]
        self.assertEqual(
            capture(phone, self.allowed), Failed(Failure.CAPTURE_NOT_ALLOWED)
        )
        self.assertEqual(phone.methods(), ["front"])

    def test_a_window_that_changes_during_the_shot_gives_no_picture(self):
        for after, reason in (
            (front(package=SHOP), Failure.CAPTURE_NOT_ALLOWED),
            *((other, Failure.MOVED) for other in OTHERS),
        ):
            with self.subTest(after=after):
                phone = FakePhone()
                phone.fronts = [front(), after]
                self.assertEqual(capture(phone, self.allowed), Failed(reason))

    def test_an_app_taken_off_the_list_during_the_shot_gets_no_picture(self):
        phone = FakePhone()
        phone.during = self.apps.clear
        self.assertEqual(
            capture(phone, self.allowed), Failed(Failure.CAPTURE_NOT_ALLOWED)
        )

    def test_a_window_that_blocks_capture_gives_no_picture(self):
        phone = FakePhone(**BLOCKED)
        self.assertEqual(capture(phone, self.allowed), Failed(Failure.CAPTURE_BLOCKED))

    def test_an_answer_that_is_no_shot_is_an_error(self):
        for broken in (shot(picture="A"), shot(picture=None), {}, None):
            with self.subTest(broken=str(broken)[:40]):
                phone = FakePhone()
                phone.shot = broken
                with self.assertRaises(CommandFailed):
                    capture(phone, self.allowed)


class Points(Pictured):
    def test_a_pixel_of_the_picture_is_the_middle_of_its_part_of_the_phone(self):
        found = self.taken(FakePhone())
        for pixel, at in (
            (Pixel(0, 0), (2, TOP + 2)),
            (Pixel(50, 100), (202, TOP + 402)),
            (Pixel(99, 199), (398, TOP + 798)),
        ):
            with self.subTest(pixel=pixel):
                on_phone = point(found, pixel)
                self.assertEqual((on_phone.x, on_phone.y), at)

    def test_a_pixel_of_a_turned_phone_goes_by_the_turned_window(self):
        phone = FakePhone(width=410, height=190)
        phone.fronts = [front(width=820, height=400, rotation=1)]
        on_phone = point(self.taken(phone), Pixel(409, 0))
        self.assertEqual((on_phone.x, on_phone.y), (819, TOP + 1))

    def test_a_pixel_outside_the_picture_is_refused(self):
        found = self.taken(FakePhone())
        for x, y in ((-1, 0), (0, -1), (100, 0), (0, 200)):
            with self.subTest(x=x, y=y), self.assertRaises(Outside):
                point(found, Pixel(x, y))


class Tapped(Pictured):
    def test_a_tap_looks_at_the_window_once_and_touches_the_point(self):
        phone = FakePhone()
        found = self.taken(phone)
        self.assertEqual(self.tap(phone, found), Done())
        self.assertEqual(phone.calls, [("front", []), ("click", [206, 430, 100])])

    def test_another_app_window_size_or_rotation_is_stale(self):
        self.apps.add(SHOP)
        for after in (front(package=SHOP), *OTHERS):
            with self.subTest(after=after):
                phone = FakePhone()
                found = self.taken(phone)
                phone.fronts = [after]
                self.assertEqual(self.tap(phone, found), Failed(Failure.STALE))
                self.assertEqual(phone.methods(), ["front"])

    def test_an_app_taken_off_the_list_is_not_tapped(self):
        phone = FakePhone()
        found = self.taken(phone)
        self.apps.clear()
        self.assertEqual(self.tap(phone, found), Failed(Failure.CAPTURE_NOT_ALLOWED))
        self.assertEqual(phone.methods(), ["front"])

    def test_a_touch_without_an_answer_is_unknown(self):
        phone = FakePhone()
        found = self.taken(phone)
        phone.clicked = Unanswered("click got no answer")
        self.assertEqual(self.tap(phone, found), Unknown())


if __name__ == "__main__":
    unittest.main()
