import argparse

import uvicorn

from simplettsworkflow.desktop.launcher import HOST, PORT, launch


def main() -> None:
    parser = argparse.ArgumentParser(description="Simple TTS Studio")
    parser.add_argument("--open-browser", action="store_true", help="启动后打开工作台")
    if parser.parse_args().open_browser:
        launch()
    else:
        uvicorn.run("simplettsworkflow.app:app", host=HOST, port=PORT)


if __name__ == "__main__":
    main()
