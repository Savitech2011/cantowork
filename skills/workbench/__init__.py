"""
CantoWork Workbench — the agent's hands-on tools.

  shell.py          run_command, manage_process
  python_runner.py  run_python
  files.py          read_file, write_file, edit_file, search_files
  planning.py       todo
  agents.py         spawn_subagent, consult_models, ask_expert
  browser.py        browser_control
  video.py          analyze_video
  media_edit.py     edit_media (FFmpeg edits to any video/audio file)
  video_export.py   export_video_project (Resolve / Final Cut / Premiere project)
  discord_tools.py  discord
"""

from skills.workbench.agents import AskExpertTool, ConsultModelsTool, SpawnSubagentTool
from skills.workbench.browser import BrowserControlTool
from skills.workbench.discord_tools import DiscordTool
from skills.workbench.files import EditFileTool, ReadFileTool, SearchFilesTool, WriteFileTool
from skills.workbench.media_edit import EditMediaTool
from skills.workbench.planning import TodoTool
from skills.workbench.python_runner import RunPythonTool
from skills.workbench.shell import ManageProcessTool, RunCommandTool
from skills.workbench.video import AnalyzeVideoTool


def workbench_tools() -> list:
    return [
        RunCommandTool(), ManageProcessTool(), RunPythonTool(),
        ReadFileTool(), WriteFileTool(), EditFileTool(), SearchFilesTool(),
        TodoTool(), SpawnSubagentTool(), ConsultModelsTool(), AskExpertTool(),
        BrowserControlTool(), AnalyzeVideoTool(), DiscordTool(),
    ]
