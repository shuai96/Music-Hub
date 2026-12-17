
import sys

from app.bootstrap import bootstrap


def main():
    app, window = bootstrap()

    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
