"""Public, issue-derived measurements. These strings run inside the pinned project images."""

PROBES = {
    "pallets__click-1915": '''
import click
from click.testing import CliRunner
def measure():
    @click.command()
    @click.option("--qux", required=True)
    def foo(qux):
        click.echo(qux)
    @click.group()
    def group():
        pass
    group.add_command(foo, "bar")
    runner = CliRunner()
    help_result = runner.invoke(group, ["bar", "--help"], prog_name="test.py")
    value_result = runner.invoke(group, ["bar"], default_map={"bar": {"qux": "val"}})
    return [("alias in help", help_result.exit_code == 0 and "test.py bar " in help_result.output),
            ("alias finds default", value_result.exit_code == 0 and value_result.output.strip() == "val")]
''',
    "ipython__traitlets-670": '''
from traitlets import List, Unicode
from traitlets.config import Application
class LabApp(Application):
    extra_labextensions_path = List(Unicode()).tag(config=True)
def measure():
    results = []
    for label, paths in [("single CLI path", ["/path/to/dir"]), ("repeated CLI paths", ["/path/to/dir", "/dev/null"])]:
        try:
            app = LabApp()
            app.parse_command_line(["--LabApp.extra_labextensions_path=" + p for p in paths])
            results.append((label, app.extra_labextensions_path == paths))
        except (Exception, SystemExit) as exc:
            results.append((label, False))
    return results
''',
    "alteryx__woodwork-640": '''
import pandas as pd
import woodwork
def measure():
    df = pd.DataFrame({"keep": [1, 2, 1], "remove": [10, 11, 12]})
    df.ww.init(logical_types={"keep": "Categorical"})
    try:
        changed = df.ww.drop(["remove"])
        cols = list(changed.columns) == ["keep"] and list(df.columns) == ["keep", "remove"]
        typed = type(changed.ww.logical_types["keep"]) is type(df.ww.logical_types["keep"])
        return [("new frame omits column", cols), ("original logical type", typed)]
    except Exception:
        return [("new frame omits column", False), ("original logical type", False)]
'''
}
