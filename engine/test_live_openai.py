"""Safe compatibility entrypoint: importing or running this file never enables live calls.

For an explicitly paid first trial use ``python cli.py run --live``. The CLI shares
an atomic USD 0.40 ledger and defaults to one prepared authored input.
"""
from cli import main

if __name__ == "__main__":
    raise SystemExit(main(["run"]))
