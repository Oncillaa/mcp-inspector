"""Inspect exported MCP definitions without a server or model."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
import re

NAME = re.compile(r"[A-Za-z0-9_.-]{1,128}")
TYPES = frozenset("array boolean integer null number object string".split())
META = frozenset("title description default examples deprecated readOnly writeOnly $comment".split())
BOUNDS = {"minimum": 1, "maximum": -1, "exclusiveMinimum": 1, "exclusiveMaximum": -1,
          "minLength": 1, "maxLength": -1, "minItems": 1, "maxItems": -1,
          "minProperties": 1, "maxProperties": -1}
FIELDS = {"type", "properties", "required", "items", "additionalProperties", "enum", "const", "$schema"}
DIALECT = "https://json-schema.org/draft/2020-12/schema"
HINTS = {"readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"}
ORDER = {"error": 0, "breaking": 1, "review": 2, "info": 3}


def ptr(path, key):
    return path + "/" + str(key).replace("~", "~0").replace("/", "~1")


def json_key(value):
    """JSON Schema's numeric equality, without treating booleans as numbers."""
    if type(value) in (int, float, Decimal):
        return ("number", value)
    if isinstance(value, dict):
        return ("object", tuple(sorted((k, json_key(v)) for k, v in value.items())))
    if isinstance(value, list):
        return ("array", tuple(map(json_key, value)))
    return (type(value).__name__, value)


def same(a, b):
    return json_key(a) == json_key(b)


@dataclass(frozen=True)
class Finding:
    level: str
    rule: str
    tool: str
    path: str
    message: str
    source: str


class Scanner:
    def __init__(self):
        self.items = set()
        self.source = "export"
        self.tool = "(export)"

    def add(self, level, rule, path, message):
        self.items.add(Finding(level, rule, self.tool, path, message, self.source))

    def error(self, path, message):
        self.add("error", "shape.invalid", path, message)

    def report(self, counts):
        ordered = sorted(self.items, key=lambda x: (ORDER[x.level], x.tool, x.path, x.source, x.rule, x.message))
        return {"report_version": 1, "tools": counts,
                "summary": {k: sum(x.level == k for x in ordered) for k in ORDER},
                "findings": [asdict(x) for x in ordered]}

    def scan(self, doc, source):
        self.source = source
        self.tool = "(export)"
        if isinstance(doc, dict) and any(k in doc for k in ("jsonrpc", "result", "error")):
            if doc.get("jsonrpc") != "2.0" or "error" in doc or not isinstance(doc.get("result"), dict):
                self.error("", "Not a successful JSON-RPC 2.0 result.")
                return {}
            doc = doc["result"]
        if isinstance(doc, dict):
            if doc.get("resultType","complete") != "complete":
                self.error("/resultType", "Expected a complete tools export.")
            if doc.get("nextCursor") not in (None, ""):
                self.error("/nextCursor", "Incomplete paginated export; supply all tool definitions.")
            doc = doc.get("tools")
        if not isinstance(doc, list):
            self.error("", "Expected tools array, tools object, or JSON-RPC result envelope.")
            return {}
        tools = {}
        for i, t in enumerate(doc):
            self.tool = "(tool index " + str(i) + ")"
            if not isinstance(t, dict) or not isinstance(t.get("name"), str):
                self.error("", "Tool must have a string name.")
                continue
            name = t["name"]
            self.tool = name
            if not NAME.fullmatch(name):
                self.add("review", "name.portability", "/name", "Name falls outside recommended ASCII characters or 1–128 length.")
            if name in tools:
                self.error("/name", "Duplicate tool name; ambiguous comparisons are blocked.")
                continue
            tools[name] = t
            s = t.get("inputSchema")
            if not isinstance(s, dict):
                self.error("/inputSchema", "Expected an input schema object.")
            else:
                if s.get("type") != "object":
                    self.add("review", "schema.root", "/inputSchema", "Input object type not explicitly declared; root handling needs review.")
                self.schema(s, "/inputSchema")
            if "outputSchema" in t:
                self.schema(t["outputSchema"], "/outputSchema")
            for k in ("description", "title"):
                if k in t and not isinstance(t[k], str):
                    self.error("/" + k, "Expected string.")
            if "annotations" in t:
                self.annotation(t["annotations"])
        return tools

    def annotation(self, value):
        if not isinstance(value, dict):
            self.error("/annotations", "Expected annotation object.")
            return
        for key in sorted(value):
            if key in HINTS and type(value[key]) is not bool:
                self.error(ptr("/annotations", key), "Expected boolean hint.")
            elif key == "title" and not isinstance(value[key], str):
                self.error(ptr("/annotations", key), "Expected title string.")
            elif key not in HINTS | {"title"}:
                self.add("review", "annotation.extension", ptr("/annotations", key), "Unmodeled annotation; inspect manually.")
        if value:
            self.add("info", "annotation.untrusted", "/annotations",
                     "Hints are unverified claims, never permission or proof of behavior.")

    def schema(self, s, path, depth=0):
        if depth > 64:
            self.error(path, "Schema nesting exceeds 64 levels.")
            return
        if type(s) is bool:
            return
        if not isinstance(s, dict):
            self.error(path, "Expected JSON Schema object or boolean.")
            return
        for key in sorted(set(s) - META - FIELDS - set(BOUNDS)):
            self.add("review", "schema.unmodeled", ptr(path, key), "Keyword is outside static rule coverage.")
        if "$schema" in s and s["$schema"] != DIALECT:
            self.add("review", "schema.dialect", ptr(path, "$schema"), "Dialect is not the supported 2020-12 subset.")
        if "type" in s:
            value = s["type"]
            members = value if isinstance(value, list) else [value]
            if not members or not all(isinstance(x, str) and x in TYPES for x in members):
                self.error(ptr(path, "type"), "Invalid type declaration.")
            elif len(set(members)) != len(members):
                self.error(ptr(path, "type"), "Repeated type.")
        props = s.get("properties", {})
        if not isinstance(props, dict):
            self.error(ptr(path, "properties"), "Expected properties object.")
            props = {}
        req = s.get("required", [])
        if not isinstance(req, list) or not all(isinstance(x, str) for x in req):
            self.error(ptr(path, "required"), "Expected array of property names.")
        else:
            if len(set(req)) != len(req):
                self.error(ptr(path, "required"), "Repeated required property.")
            if set(req) - set(props):
                self.add("review", "schema.required_undeclared", ptr(path, "required"),
                         "Required property lacks a declaration here (may be valid with open objects/composition).")
        for key, sub in props.items():
            self.schema(sub, ptr(ptr(path, "properties"), key), depth + 1)
        for key in ("items", "additionalProperties"):
            if key in s:
                self.schema(s[key], ptr(path, key), depth + 1)
        if "enum" in s:
            vals = s["enum"]
            if not isinstance(vals, list) or not vals:
                self.error(ptr(path, "enum"), "Expected a nonempty enum array.")
            elif len({json_key(x) for x in vals}) != len(vals):
                self.add("review", "schema.enum_duplicates", ptr(path, "enum"), "Enum contains repeated values.")
        for k in BOUNDS.keys() & s.keys():
            v = s[k]
            if type(v) not in (int, float, Decimal):
                self.error(ptr(path, k), "Expected numeric bound.")
            elif k.endswith(("Length", "Items", "Properties")) and (v < 0 or int(v) != v):
                self.error(ptr(path, k), "Expected nonnegative integer.")

    @staticmethod
    def domain(s):
        if "type" not in s:
            return set(TYPES)
        v = s["type"]
        result = set(v if isinstance(v, list) else [v])
        if "number" in result:
            result.add("integer")
        return result

    @staticmethod
    def finite_set(s):
        sets = []
        if "enum" in s:
            sets.append({json_key(x) for x in s["enum"]})
        if "const" in s:
            sets.append({json_key(s["const"])})
        return set.intersection(*sets) if sets else None

    @staticmethod
    def limits(s, stem, sign):
        regular = s.get(stem)
        exclusive = s.get("exclusive" + stem.title())
        def signed(v):
            # Decimal arithmetic uses a context precision; copy_negate is exact.
            return v if sign == 1 else v.copy_negate() if isinstance(v, Decimal) else -v
        if stem not in ("minimum", "maximum"):
            return float("-inf") if regular is None else signed(regular)
        opts = [(float("-inf"), False)]
        if regular is not None:
            opts.append((signed(regular), False))
        if exclusive is not None:
            opts.append((signed(exclusive), True))
        return max(opts)

    def diff_schema(self, a, b, path, incoming, depth=0, ancestor_complex=False):
        if same(a,b):
            return
        if type(a) is bool or type(b) is bool:
            if type(a) is bool and type(b) is bool and not ancestor_complex:
                self.add("breaking" if (not b)==incoming else "info", "schema.boolean", path, "Boolean schema changed.")
            else:
                self.add("review", "schema.boolean", path, "Boolean schema changed.")
            return
        # If opaque keywords participate, independent monotonic rules remain
        # useful observations but not a proof of breaking behavior.
        complex_schema = any(set(s)-META-FIELDS-set(BOUNDS) or s.get("$schema",DIALECT)!=DIALECT for s in (a,b))
        if complex_schema:
            self.add("review","schema.complex_change",path,"Changed schema uses unsupported keywords or dialect.")
        complex_schema = ancestor_complex or complex_schema
        def change(rule, loc, narrows, msg):
            level = "breaking" if narrows == incoming else "info"
            self.add("review" if complex_schema else level, rule, loc, msg)
        x,y = self.domain(a),self.domain(b)
        if x != y:
            bad = bool(x-y if incoming else y-x)
            change("schema.type",ptr(path,"type"),bad==incoming,"Allowed type domain changed.")
        x,y = self.finite_set(a),self.finite_set(b)
        if x != y:
            origin, accepted = (x,y) if incoming else (y,x)
            bad = accepted is not None and (origin is None or bool(origin-accepted))
            change("schema.values",path,bad==incoming,"Enum/const domain changed.")
        for key,sign in BOUNDS.items():
            if key.startswith("exclusive"):
                continue
            x,y = self.limits(a,key,sign),self.limits(b,key,sign)
            if x!=y:
                change("schema.bound",ptr(path,key),y>x,"Effective bound changed.")
        ra,rb = set(a.get("required",[])),set(b.get("required",[]))
        for k in sorted(ra^rb):
            change("schema.required",ptr(ptr(path,"required"),k),k in rb,"Field presence guarantee changed.")
        pa,pb = a.get("properties",{}),b.get("properties",{})
        for k in sorted(set(pa)|set(pb)):
            loc=ptr(ptr(path,"properties"),k)
            if k in pa and k in pb:
                self.diff_schema(pa[k],pb[k],loc,incoming,depth+1,complex_schema)
            else:
                # A declaration can modify validation of a key even if optional.
                self.add("review","schema.property",loc,"Property declaration added or removed.")
        x,y=a.get("additionalProperties",True),b.get("additionalProperties",True)
        if type(x) is bool and type(y) is bool and x!=y:
            change("schema.additional",ptr(path,"additionalProperties"),not y,"Open-object policy changed.")
        elif not same(x,y):
            self.diff_schema(x,y,ptr(path,"additionalProperties"),incoming,depth+1,complex_schema)
        if "items" in a or "items" in b:
            self.diff_schema(a.get("items",{}),b.get("items",{}),ptr(path,"items"),incoming,depth+1,complex_schema)
        for k in sorted((set(a)|set(b)) & META):
            if k not in a or k not in b or not same(a[k],b[k]):
                self.add("review","schema.metadata",ptr(path,k),"Schema metadata changed; inspect model-facing context.")

    def compare(self, a, b):
        self.source = "diff"
        for name in sorted(set(a)|set(b)):
            self.tool = name
            if name not in b:
                self.add("breaking", "tool.removed", "/name", "Previously declared tool is missing.")
            elif name not in a:
                self.add("info","tool.added","/name","Tool added.")
            else:
                old,new=a[name],b[name]
                self.diff_schema(old["inputSchema"],new["inputSchema"],"/inputSchema",True)
                if ("outputSchema" in old) != ("outputSchema" in new):
                    self.add("review","output.presence","/outputSchema","Structured-output schema added or removed.")
                elif "outputSchema" in old:
                    self.diff_schema(old["outputSchema"],new["outputSchema"],"/outputSchema",False)
                for key in sorted((set(old)|set(new))-{"name","inputSchema","outputSchema"}):
                    if key not in old or key not in new or not same(old[key],new[key]):
                        self.add("review","tool.metadata",ptr("",key),"Tool metadata changed. Claims are not verified.")


def inspect(document):
    scanner=Scanner()
    tools=scanner.scan(document,"export")
    return scanner.report({"export":len(tools)})


def compare(before,after):
    scanner=Scanner()
    a=scanner.scan(before,"before")
    b=scanner.scan(after,"after")
    if not any(f.level=="error" for f in scanner.items):
        scanner.compare(a,b)
    return scanner.report({"before":len(a),"after":len(b)})
