import sys
from pathlib import Path


def remove_tc_blocks(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if not text:
        # Keep empty files empty
        return

    out: list[str] = []
    in_tc = False
    for line in text.splitlines():
        if line == "if TYPE_CHECKING:":
            in_tc = True
            continue

        if in_tc and (line.startswith("    ") or not line):
            line = line.removeprefix("    ")
        elif in_tc:
            in_tc = False

        out.append(line)

    text = "\n".join(out).rstrip("\n")
    path.write_text(f"{text}\n", encoding="utf-8")


def main() -> None:
    for file in sys.argv[1:]:
        remove_tc_blocks(Path(file))


if __name__ == "__main__":
    main()
