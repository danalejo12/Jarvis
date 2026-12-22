"""Check native sign-ins; --test sends one real inference using plan quota."""
import argparse
import json
import os
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--test", choices=["codex", "claude", "opencode"], help="Send one minimal real inference; consumes native plan quota.")
    parser.add_argument("--model", default="", help="Optional native model; required for OpenCode if not configured.")
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    import django
    django.setup()
    from api.cli_runtime import CliError, list_engines, run_cli
    print(json.dumps(list_engines(refresh=True), ensure_ascii=True, indent=2))
    if args.test:
        try:
            text, inputs, outputs = run_cli(args.test, [{"role": "user", "content": "Responde únicamente VELASOFT_OK. Prueba mínima; no uses herramientas."}], args.model)
        except CliError as error:
            print(json.dumps({"engine": args.test, "verified": False, "error": str(error)}, ensure_ascii=True))
            return 1
        verified = text.strip() == "VELASOFT_OK"
        print(json.dumps({"engine": args.test, "verified": verified, "input_tokens": inputs, "output_tokens": outputs}, ensure_ascii=True))
        return 0 if verified else 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
