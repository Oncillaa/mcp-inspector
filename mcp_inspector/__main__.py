import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path
import sys
import unicodedata

from .html_report import render_html
from . import __version__
from .core import inspect, compare

MAX_BYTES=4*1024*1024
MAX_NUMBER_CHARS=512
MAX_EXPONENT=1024


def load(filename):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:
                raise ValueError("Repeated JSON key.")
            d[k]=v
        return d
    def number(s):
        if len(s)>MAX_NUMBER_CHARS:
            raise ValueError("Numeric literal exceeds 512 characters.")
        try:
            n=Decimal(s)
        except InvalidOperation:
            raise ValueError("Invalid numeric literal.") from None
        if not n.is_finite():
            raise ValueError("Nonfinite numeric literal.")
        if abs(n.as_tuple().exponent)>MAX_EXPONENT or abs(n.adjusted())>MAX_EXPONENT:
            raise ValueError("Numeric exponent exceeds supported range.")
        return n
    def integer(s):
        if len(s)>MAX_NUMBER_CHARS:
            raise ValueError("Numeric literal exceeds 512 characters.")
        return int(s)
    p=Path(filename)
    if not p.is_file():
        raise ValueError("Supply a local regular file.")
    with p.open("rb") as f:
        data=f.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        raise ValueError("Input exceeds four MiB.")
    return json.loads(data.decode("utf-8-sig"),object_pairs_hook=pairs,parse_float=number,parse_int=integer,parse_constant=number)


def clean(text):
    return "".join(c if unicodedata.category(c)[0]!="C" else ascii(c)[1:-1] for c in text)


def render(result):
    lines=["MCP Contract Inspector | "+" · ".join(f"{n} {k}" for k,n in result["summary"].items())]
    for f in result["findings"]:
        lines += ["",f"[{f['level'].upper()}] {clean(f['tool'])} ({f['source']})",
                  f"  {f['rule']}: {f['message']}", f"  {clean(f['path']) or '/'}"]
    lines += ["","Static findings only. No tool was executed; no safety or compatibility is guaranteed."]
    return "\n".join(lines)


def _configure_output():
    """Use UTF-8 for pipes and files, without changing an interactive console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        isatty = getattr(stream, "isatty", None)
        if callable(reconfigure) and callable(isatty) and not isatty():
            reconfigure(encoding="utf-8", errors="backslashreplace")


def main(argv=None):
    _configure_output()
    cli=argparse.ArgumentParser(description="Review local MCP tool-definition exports. Never connects to an MCP server.")
    cli.add_argument("--version",action="version",version=__version__)
    sub=cli.add_subparsers(dest="mode",required=True)
    for name in ("inspect","diff"):
        p=sub.add_parser(name)
        p.add_argument("before")
        if name=="diff":
            p.add_argument("after")
        p.add_argument("--format",choices=("text","json","html"),default="text")
        p.add_argument("--fail-on",choices=("breaking","review","never"),default="breaking")
    args=cli.parse_args(argv)
    try:
        a=load(args.before)
        result=inspect(a) if args.mode=="inspect" else compare(a,load(args.after))
    except (OSError,ValueError,RecursionError) as e:
        print("mcp-inspector: "+clean(str(e)),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=True,indent=2) if args.format=="json" else render_html(result) if args.format=="html" else render(result))
    counts=result["summary"]
    if counts["error"]:
        return 2
    return int(args.fail_on!="never" and (counts["breaking"] or (args.fail_on=="review" and counts["review"]))>0)


if __name__=="__main__":
    sys.exit(main())
