from html import escape
import logging
import os

from pathlib import Path
from string import Template

from amok.workspace import Workspace, RunState, PhaseState, TaskState


REPORT_TEMPLATE = Template("""\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Amok Build Report — ${run_id}</title>
<style>
  body { font-family: sans-serif; margin: 2em; background: #fafafa; color: #222; }
  h1 { color: #333; }
  h2 { color: #555; margin-top: 1.5em; border-bottom: 1px solid #ccc; padding-bottom: 0.3em; }
  table { border-collapse: collapse; width: 100%; margin-top: 0.5em; }
  th, td { border: 1px solid #ddd; padding: 6px 12px; text-align: left; }
  th { background: #f0f0f0; }
  .success { color: #2a7b2a; font-weight: bold; }
  .failed { color: #c0392b; font-weight: bold; }
  .pending { color: #888; }
  .running { color: #2980b9; }
  .skipped { color: #999; font-style: italic; }
  .summary { margin: 1em 0; padding: 1em; border-radius: 6px; }
  .summary-success { background: #d4edda; border: 1px solid #c3e6cb; }
  .summary-failed { background: #f8d7da; border: 1px solid #f5c6cb; }
  .summary-pending { background: #fff3cd; border: 1px solid #ffeaa7; }
  .elapsed { color: #777; font-size: 0.9em; }
  .note { color: #8a6d3b; font-size: 0.85em; }
  .error { color: #c0392b; font-size: 0.85em; margin-top: 0.3em; }
</style>
</head>
<body>
<h1>Amok Build Report</h1>
<div class="summary summary-${overall_status}">
  <strong>Run ID:</strong> ${run_id}<br>
  <strong>Runner:</strong> ${runner}<br>
  <strong>Overall Status:</strong> <span class="${overall_status}">${overall_status}</span><br>
  <strong>Phases:</strong> ${phase_count} &nbsp;|&nbsp;
  <strong>Total tasks:</strong> ${task_count}
</div>

${phases_html}

</body>
</html>
""")

PHASE_HEADER = Template("""\
<h2>${phase_name} — <span class="${status}">${status}</span>
<span class="elapsed">(${elapsed})</span></h2>
""")

PHASE_ERROR = Template("""\
<p class="error">Error: ${error}</p>
""")


def _format_elapsed(seconds: float) -> str:
	if seconds < 60:
		return f"{seconds:.1f}s"
	minutes = int(seconds // 60)
	secs = seconds % 60
	return f"{minutes}m {secs:.0f}s"


def _status_class(status: str) -> str:
	return status if status in ("success", "failed", "pending", "running", "skipped") else "pending"


def _render_phase(name: str, ps: PhaseState) -> str:
	html = PHASE_HEADER.substitute(
		phase_name = name,
		status = ps.status,
		elapsed = _format_elapsed(ps.elapsed_s),
	)

	if ps.error:
		html += PHASE_ERROR.substitute(error = ps.error)

	if ps.tasks:
		html += "<table>\n<tr><th>Component</th><th>Status</th><th>Time</th><th>Error</th><th>Note</th></tr>\n"
		for task_name, ts in ps.tasks.items():
			error_cell = ts.error or ""
			html += (
				f'<tr>'
				f'<td>{task_name}</td>'
				f'<td class="{_status_class(ts.status)}">{ts.status}</td>'
				f'<td class="elapsed">{_format_elapsed(ts.elapsed_s)}</td>'
				f'<td class="error">{error_cell}</td>'
				f'<td class="note">{escape(ts.note or "")}</td>'
				f'</tr>\n'
			)
		html += "</table>\n"

	return html


def generate_report(workspace: Workspace, state: RunState, report_dir: Path) -> Path:
	"""Generate an HTML report from the run state and write it to report_dir."""
	os.makedirs(report_dir, exist_ok = True)

	phases_html = ""
	task_count = 0
	has_failure = False

	for phase_name, ps in state.phases.items():
		phases_html += _render_phase(phase_name, ps)
		task_count += len(ps.tasks)
		if ps.status == "failed":
			has_failure = True

	if has_failure:
		overall = "failed"
	elif all(ps.status == "success" for ps in state.phases.values()):
		overall = "success"
	else:
		overall = "pending"

	html = REPORT_TEMPLATE.substitute(
		run_id = state.run_id,
		runner = state.runner,
		overall_status = overall,
		phase_count = len(state.phases),
		task_count = task_count,
		phases_html = phases_html,
	)

	output_file = report_dir / "index.html"
	with open(output_file, "w") as f:
		f.write(html)

	return output_file
