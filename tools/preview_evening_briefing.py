"""Create an unpublished evening pilot. No Instagram/YouTube publish code here."""
import argparse
import json
from pathlib import Path


def main():
    from dotenv import load_dotenv
    from tools.evening_sources import collect_reports
    from tools.evening_script import build_script
    from tools.evening_render import dump, render
    load_dotenv(Path.cwd() / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--script-only", action="store_true")
    parser.add_argument("--render-existing", action="store_true")
    parser.add_argument("--pilot", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.render_existing:
        script = json.loads((args.output / "script.json").read_text())
        if script["date"] != args.date:
            raise ValueError("Existing preview has a different date")
    else:
        sources = collect_reports(args.date)
        dump(args.output / "sources.json", sources)
        print("Independent closing reports: " + ", ".join(s["newsroom"] for s in sources), flush=True)
        script = build_script(sources, args.date, args.output / "writing")
        dump(args.output / "script.json", script)
    if not args.script_only:
        render(script, args.output, pilot=args.pilot)
    print(json.dumps({"unpublished": True, "output": str(args.output),
                      "title": script["title"], "narration": script["narration"]}, indent=2))


if __name__ == "__main__":
    main()
