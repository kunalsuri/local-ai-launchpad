"""Property tests with the standard library: say what must hold for every input, then try many made-up inputs.

An example test checks the case its author thought of. check() makes `cases` inputs from a fixed seed, so every run and
every machine tries the same ones (rule 2), and a failure is made smaller before it is shown:

    check(self, make=lambda rng: text(rng), holds=lambda t: self.assertEqual(decode(encode(t)), t))

To look further than the fixed cases (a hunt, not part of the normal run):
    LP_TEST_SEED=7 LP_TEST_CASES=20 python launchpad/tests/run.py -k test_properties
tries another seed and 20 times as many inputs. A failure found that way gets an example test of its own.
"""
import copy
import os
import random

# Characters that broke something here or often do: every line end str.splitlines() knows (JSON allows most of them
# unescaped inside a string), quotes and shell characters, bytes no UTF-8 text has, wide and combining characters.
NASTY = ("\n", "\r", "\r\n", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029", "\x00", "\x1b", "\t", " ", "=",
         "'", '"', "\\", "`", "$", ";", "&", "|", "<", ">", "%", "..", "/", ":", "\u2018", "\u200b", "\ufeff", "\u0301", "\U0001f600",
         "data:", "[DONE]")
LONE_SURROGATE = "\udcff"       # a file name on Linux that is not UTF-8 holds one of these; it cannot be encoded

# Values that are valid JSON for Python and not what a reader expects.
ODD_JSON = (None, True, False, 0, -1, 1.5, 10 ** 30, float("inf"), float("nan"), "", "x", "1e5", "\x00", "\ud800", [], {},
            [None], [[]], {"a": 1}, [{}], "x" * 3000)


def text(rng: random.Random, longest: int = 12, extra=()) -> str:
    """Plain letters mixed with the characters above."""
    parts = NASTY + tuple(extra)
    return "".join(rng.choice(parts) if rng.random() < 0.5 else rng.choice("abcXYZ019 é") for _ in range(rng.randint(0, longest)))


def _paths(value, path=()) -> list:
    found = [path]
    items = value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ()
    for key, child in items:
        found += _paths(child, path + (key,))
    return found


def damaged_json(rng: random.Random, value, most: int = 3):
    """A copy of a JSON value in which 1 to `most` places are gone or hold something odd: what a changed or broken web API,
    or another program, can send."""
    value = copy.deepcopy(value)
    for _ in range(rng.randint(1, most)):
        path = rng.choice(_paths(value))
        odd = copy.deepcopy(rng.choice(ODD_JSON))
        if not path:
            return odd
        parent = value
        for key in path[:-1]:
            parent = parent[key]
        if rng.random() < 0.2:
            del parent[path[-1]]
        else:
            parent[path[-1]] = odd
    return value


def damaged_bytes(rng: random.Random, data: bytes, most: int = 4) -> bytes:
    """Changed bytes, whole numbers overwritten with extreme ones, and sometimes the end cut off. Half of the damage is in
    the first 400 bytes, where a file keeps its counts and lengths."""
    out = bytearray(data)
    for _ in range(rng.randint(1, most)):
        at = rng.randrange(min(400, len(out)) if rng.random() < 0.5 else len(out))
        if rng.random() < 0.5:
            out[at] = rng.randrange(256)
        else:
            out[at:at + 8] = rng.choice((b"\xff" * 8, bytes(8), (1 << 63).to_bytes(8, "little"), (9).to_bytes(4, "little") * 2))
    if rng.random() < 0.2:
        del out[rng.randrange(1, len(out)):]
    return bytes(out)


def _smaller(value):
    """Simpler versions of a failing input, the biggest steps first."""
    if isinstance(value, (str, bytes, list)):
        step = len(value) // 2
        while step:
            for at in range(0, len(value), step):
                yield value[:at] + value[at + step:]
            step //= 2
    if isinstance(value, dict):
        for key in value:
            yield {k: v for k, v in value.items() if k != key}
    if isinstance(value, (list, tuple, dict)):
        for key, child in list(value.items() if isinstance(value, dict) else enumerate(value)):
            for less in _smaller(child):
                if isinstance(value, dict):
                    yield {**value, key: less}
                else:
                    yield value[:key] + type(value)((less,)) + value[key + 1:]


def _fails(holds, value):
    try:
        holds(value)
    except Exception as e:                          # noqa: BLE001 - any exception is a failure of the property
        return e
    return None


def shrink(holds, value, error, tries: int = 400) -> tuple:
    """A smaller input that fails with the same kind of exception -> (input, its exception)."""
    going = True
    while going:
        going = False
        for less in _smaller(value):
            tries -= 1
            if tries < 0:
                return value, error
            found = _fails(holds, less)
            if type(found) is type(error):
                value, error, going = less, found, True
                break
    return value, error


def check(test, make, holds, cases: int = 200) -> None:
    """holds(make(rng)) must not raise, for `cases` inputs. A failure names the seed, the case and the smallest input."""
    seed = os.environ.get("LP_TEST_SEED", "0")
    for n in range(cases * int(os.environ.get("LP_TEST_CASES", "1"))):
        value = make(random.Random(f"{seed}/{n}"))          # each case has its own generator: case 57 is always the same
        error = _fails(holds, value)
        if error is not None:
            value, error = shrink(holds, value, error)
            raise test.failureException(f"seed {seed}, case {n}: {type(error).__name__}: {ascii(str(error))[1:-1]}\n"
                                        f"  smallest input found: {ascii(value)[:1500]}") from error
