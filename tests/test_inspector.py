import contextlib
import copy
import io
import os
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from mcp_inspector.core import compare, inspect
from mcp_inspector.__main__ import main

ROOT=Path(__file__).resolve().parents[1]
A=ROOT/"examples/v1.json"
B=ROOT/"examples/v2.json"


def tool(input_schema=None, output_schema=None):
    value={"name":"calculate", "inputSchema":{"type":"object", **(input_schema or {})}}
    if output_schema is not None:
        value["outputSchema"]=output_schema
    return value


def difference(a,b,key):
    return [x for x in compare([a],[b])["findings"] if x["rule"]==key]


class Inspect(unittest.TestCase):
    def test_formats(self):
        for d in ([tool()], {"tools":[tool()]}, {"jsonrpc":"2.0","id":9,"result":{"tools":[tool()]}}):
            self.assertEqual(inspect(d)["summary"],{"error":0,"breaking":0,"review":0,"info":0})

    def test_incomplete(self):
        self.assertEqual(inspect({"tools":[tool()],"nextCursor":"p2"})["summary"]["error"],1)
        self.assertGreater(inspect({"jsonrpc":"2.0","error":{"code":-1}})["summary"]["error"],0)

    def test_names_and_duplicates(self):
        result=inspect([tool(),{**tool(),"name":"calculate"}, {**tool(),"name":"bad name"}])
        self.assertEqual(result["summary"]["error"],1)
        self.assertEqual(result["summary"]["review"],1)
        self.assertEqual(inspect([tool(),{**tool(),"name":"Calculate"}])["summary"]["error"],0)

    def test_invalid_export_suppresses_diff(self):
        result=compare([tool(),tool()],[])
        self.assertEqual(result["summary"]["error"],1)
        self.assertEqual(result["summary"]["breaking"],0)

    def test_valid_open_property(self):
        a=tool({"required":["unlisted"]})
        r=inspect([a])
        self.assertEqual(r["summary"]["error"],0)
        self.assertEqual(r["summary"]["review"],1)

    def test_invalid_shapes(self):
        for spec in ({"properties":[]},{"required":[1]},{"required":["x","x"]},
                     {"type":["object","object"]},{"properties":{"x":None}},
                     {"enum":[]},{"minItems":-1},{"minLength":True}):
            self.assertGreater(inspect([tool(spec)])["summary"]["error"],0,spec)

    def test_annotations_untrusted(self):
        d=tool()
        d["annotations"]={"readOnlyHint":True,"destructiveHint":False}
        r=inspect([d])
        self.assertEqual(r["summary"]["info"],1)
        self.assertEqual(r["findings"][0]["rule"],"annotation.untrusted")
        d["annotations"]["readOnlyHint"]="yes"
        self.assertEqual(inspect([d])["summary"]["error"],1)

    def test_annotations_and_descriptions_changed_without_echo(self):
        a,b=tool(),tool()
        a["description"]="old"
        b["description"]="Untrusted descriptor text"
        b["annotations"]={"readOnlyHint":True}
        report=compare([a],[b])
        self.assertEqual(report["summary"]["review"],2)
        self.assertNotIn("Untrusted descriptor text",json.dumps(report))

    def test_opaque_external_reference_never_resolved(self):
        d=tool({"$ref":"https://example.invalid/schema"})
        r=inspect([d])
        self.assertEqual(r["summary"]["review"],1)

    def test_required_direction(self):
        a,b={"properties":{"x":{"type":"number"}}},{"properties":{"x":{"type":"number"}},"required":["x"]}
        self.assertEqual(difference(tool(a),tool(b),"schema.required")[0]["level"],"breaking")
        self.assertEqual(difference(tool(output_schema=b),tool(output_schema=a),"schema.required")[0]["level"],"breaking")

    def test_enum_direction_and_numeric_equality(self):
        a,b={"enum":[1,2]},{"enum":[1.0,2,3]}
        self.assertEqual(difference(tool(output_schema=a),tool(output_schema=b),"schema.values")[0]["level"],"breaking")
        self.assertEqual(difference(tool(a),tool(b),"schema.values")[0]["level"],"info")
        self.assertFalse(difference(tool({"enum":[1,True]}),tool({"enum":[True,1.0]}),"schema.values"))
        self.assertEqual(difference(tool({"enum":[1,True]}),tool({"enum":[1]}),"schema.values")[0]["level"],"breaking")

    def test_types_and_bounds(self):
        a,b=tool({"properties":{"x":{"type":"number","minimum":1}}}),tool({"properties":{"x":{"type":"integer","exclusiveMinimum":1}}})
        for rule in ("schema.bound","schema.type"):
            self.assertEqual(difference(a,b,rule)[0]["level"],"breaking")

    def test_no_false_change_effective_bound(self):
        a,b=tool({"properties":{"n":{"minimum":3}}}),tool({"properties":{"n":{"minimum":3,"exclusiveMinimum":2}}})
        self.assertFalse(difference(a,b,"schema.bound"))

    def test_additional_properties(self):
        self.assertEqual(difference(tool(),tool({"additionalProperties":False}),"schema.additional")[0]["level"],"breaking")

    def test_complex_schema_hand_review(self):
        a,b=tool({"allOf":[{}],"properties":{"x":{}}}),tool({"allOf":[{}],"properties":{"x":{}},"required":["x"]})
        self.assertEqual(difference(a,b,"schema.required")[0]["level"],"review")

    def test_complex_parent_review(self):
        a,b=tool({"allOf":[{"properties":{"x":{"type":"integer"}}}],"properties":{"x":{"type":"number"}}}),tool({"allOf":[{"properties":{"x":{"type":"integer"}}}],"properties":{"x":{"type":"integer"}}})
        self.assertEqual(difference(a,b,"schema.type")[0]["level"],"review")

    def test_boolean_schemas(self):
        a,b=tool({"properties":{"x":True}}),tool({"properties":{"x":False}})
        self.assertEqual(difference(a,b,"schema.boolean")[0]["level"],"breaking")
        self.assertEqual(difference(b,a,"schema.boolean")[0]["level"],"info")
        self.assertEqual(difference(tool(output_schema=False),tool(output_schema=True),"schema.boolean")[0]["level"],"breaking")
        a["inputSchema"]["allOf"]=[{}]
        self.assertEqual(difference(a,b,"schema.boolean")[0]["level"],"review")

    def test_rpc_malformed_or_partial(self):
        for d in ({"jsonrpc":"2.0","error":{"code":-1},"tools":[]},
                  {"jsonrpc":"2.0","tools":[]},{"jsonrpc":"2.0","result":[]},
                  {"jsonrpc":"2.0","result":{"resultType":"input_required","tools":[]}}):
            self.assertGreater(inspect(d)["summary"]["error"],0,d)

    def test_non_object_output(self):
        a,b=tool(output_schema={"type":"string"}),tool(output_schema={"type":["string","null"]})
        self.assertEqual(difference(a,b,"schema.type")[0]["level"],"breaking")

    def test_output_presence(self):
        self.assertEqual(difference(tool(),tool(output_schema=True),"output.presence")[0]["level"],"review")

    def test_reordered_tools(self):
        a,b=tool(),{**tool(),"name":"other"}
        self.assertFalse(compare([a,b],[b,a])["findings"])

    def test_fixtures(self):
        r=compare(json.loads(A.read_text(encoding="utf-8")),json.loads(B.read_text(encoding="utf-8")))
        self.assertEqual(r["summary"],{"error":0,"breaking":3,"review":2,"info":2})


def run(*a):
    return subprocess.run([sys.executable,"-m","mcp_inspector",*map(str,a)],cwd=ROOT,text=True,encoding="utf-8",capture_output=True)


class CLI(unittest.TestCase):
    def test_utf8_redirected_even_with_cp1252(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252", PYTHONUTF8="0")
        cmd = [sys.executable, "-m", "mcp_inspector", "diff", str(A), str(B)]
        result = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout.decode("utf-8").splitlines(), (ROOT/"examples/report.txt").read_text(encoding="utf-8").splitlines())
        self.assertIn("·".encode("utf-8"), result.stdout)
        error = subprocess.run([*cmd, "--unknown-猫"], cwd=ROOT, env=env, capture_output=True)
        self.assertEqual(error.returncode, 2)
        self.assertIn("猫", error.stderr.decode("utf-8"))

    def test_stringio_streams_supported(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(main(["diff", str(A), str(B)]), 1)
        self.assertIn("·", out.getvalue())
        self.assertEqual(err.getvalue(), "")

    def test_golden(self):
        r=run("diff",A,B)
        self.assertEqual(r.returncode,1)
        self.assertEqual(r.stdout,(ROOT/"examples/report.txt").read_text(encoding="utf-8"))

    def test_json(self):
        r=run("diff",A,B,"--format","json","--fail-on","never")
        self.assertEqual(r.returncode,0)
        self.assertEqual(json.loads(r.stdout)["summary"]["breaking"],3)

    def test_review_gate(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.json"
            p.write_text(json.dumps([tool({"$ref":"file:///not-read"})]), encoding="utf-8")
            self.assertEqual(run("inspect",p).returncode,0)
            self.assertEqual(run("inspect",p,"--fail-on","review").returncode,1)

    def test_invalid_file(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.json"
            for content in ('{"tools":[],"tools":[]}', '{"n":NaN}', '{"n":1e9999}'):
                p.write_text(content, encoding="utf-8")
                r=run("inspect",p)
                self.assertEqual(r.returncode,2)
                self.assertFalse(r.stdout)
            p.write_text(json.dumps([tool(),tool()]), encoding="utf-8")
            r=run("inspect",p,"--format","json","--fail-on","never")
            self.assertEqual(r.returncode,2)
            self.assertEqual(json.loads(r.stdout)["summary"]["error"],1)

    def test_no_remote_path(self):
        self.assertEqual(run("inspect","https://example.invalid/export.json").returncode,2)

    def test_decimal_precision_and_limits(self):
        with tempfile.TemporaryDirectory() as td:
            a,b=Path(td)/"a.json",Path(td)/"b.json"
            def write(p,value,key="const"):
                p.write_text('{"tools":[{"name":"n","inputSchema":{"type":"object","properties":{"n":{"'+key+'":'+value+'}}}}]}', encoding="utf-8")
            x,y="9007199254740992.0","9007199254740993.0"
            write(a,x); write(b,y)
            r=run("diff",a,b,"--format","json")
            self.assertEqual(r.returncode,1)
            self.assertEqual(json.loads(r.stdout)["summary"]["breaking"],1)
            write(a,"9"*40+".1","maximum"); write(b,"9"*40+".0","maximum")
            self.assertEqual(run("diff",a,b).returncode,1)
            write(a,"1"); write(b,"1.0")
            self.assertEqual(run("diff",a,b).returncode,0)
            for value in ("1e1025","1e-1025","9"*513,"0."+"1"*513):
                write(a,value)
                self.assertEqual(run("inspect",a).returncode,2)

    def test_terminal_control_escaped(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"test.json"
            p.write_text(json.dumps([{**tool(),"name":"\x1b[31m"}]), encoding="utf-8")
            r=run("inspect",p)
            self.assertNotIn("\x1b",r.stdout)
            self.assertIn("name.portability",r.stdout)


if __name__=="__main__":
    unittest.main()
