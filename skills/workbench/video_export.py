"""
CantoWork Workbench — open a CantoWork video in a desktop editor

Exports a video CantoWork made (or any video file) as a project for
DaVinci Resolve, Final Cut Pro or Premiere Pro: the footage, images and
audio at their exact times on separate tracks, the text and motion graphics
as one transparent layer on top, and the finished video for comparison.
The work happens in utils/editor_export.py.
"""

from core.engine import trust
from skills.workbench.base import WorkbenchTool, fail, ok
from utils import editor_export


def _stamp(sec: float) -> str:
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


class ExportVideoProjectTool(WorkbenchTool):
    tool_name = "export_video_project"
    summary = ("Export a video as a project the user can keep editing in DaVinci Resolve, Final Cut Pro "
               "or Premiere Pro. For a video CantoWork made, every clip, image, voiceover and music "
               "track lands at its exact time on its own track, the text and motion graphics come in "
               "as one transparent layer on top, and the finished video sits on a switched-off track "
               "for comparison. Any other video file comes in as one clip. Writes a folder with the "
               "timeline files (.fcpxml for Final Cut and Resolve, .xml for Premiere), the media, the "
               "on-screen text as .srt and a README, and opens it. The graphics layer takes about as "
               "long to render as the video did. Use when the user wants to edit a video in their own "
               "editor, or asks for the project / timeline / layers.")
    params = {
        "video": {"type": "string",
                  "description": "The video's name as create_video / edit_video use it, or the path of "
                                 "a video file. Leave empty for the most recent CantoWork video."},
        "graphics_layer": {"type": "boolean",
                           "description": "Render the text and graphics as a transparent layer (default "
                                          "true). Set false for a quicker export with footage and audio only."},
        "output_folder": {"type": "string",
                          "description": "Optional folder to put the export in. Default: the user's Videos "
                                         "folder under CantoWork/Editor exports."},
        "open_folder": {"type": "boolean", "description": "Open the folder when done (default true)."},
    }

    async def run(self, confirmed, progress, video: str = "", graphics_layer: bool = True,
                  output_folder: str = "", open_folder: bool = True, **_):
        async def say(text):
            await self.report(progress, text)

        try:
            r = await editor_export.export(video=video or "", graphics_layer=graphics_layer is not False,
                                           output_root=output_folder or "", progress=say)
        except FileNotFoundError as e:
            return fail(str(e))
        if open_folder is not False and trust.is_owner():
            try:
                from utils.osutil import reveal_path
                reveal_path(r["folder"])
            except Exception:
                pass
        parts = [f"{r['clips']} clips on {r['video_tracks']} video and {r['audio_tracks']} audio tracks",
                 f"{r['width']}x{r['height']} @ {r['fps']} fps, {_stamp(r['duration'])}"]
        lines = [
            f"Exported '{r['name']}' for editing ({'; '.join(parts)}).",
            f"Folder: `{r['folder']}`",
            "- DaVinci Resolve: File > Import > Timeline, pick the .fcpxml",
            "- Final Cut Pro: File > Import > XML, pick the .fcpxml",
            "- Premiere Pro: File > Import, pick the (Premiere).xml",
            "Graphics layer: " + ("included (transparent, on top of the footage)." if r["graphics_layer"]
                                  else "not included."),
            "Finished video: " + ("included on a switched-off top track." if r["reference"] else "not included."),
        ]
        if r["notes"]:
            lines.append("Notes: " + " ".join(r["notes"]))
        lines.append("Tell the user the folder name and which file to import in their editor. If they move "
                     "the folder, their editor's Relink / Link Media fixes the paths.")
        return ok("\n".join(lines), folder=r["folder"], files=r["files"])
