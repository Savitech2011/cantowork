"""
CantoWork Agent — Document Skill
Generates professionally designed documents, spreadsheets, and PDFs with analytics.
"""

import os
import json
import uuid
import datetime
# The document libraries (matplotlib, pandas, python-docx, openpyxl, fpdf) take
# ~3 s to import, so they load the first time a document is made, not at start-up.
plt = pd = docx = Document = Inches = Pt = RGBColor = WD_ALIGN_PARAGRAPH = qn = OxmlElement = None
openpyxl = Workbook = Font = Color = Alignment = PatternFill = Border = Side = dataframe_to_rows = FPDF = None
_LIBS_LOADED = False
import threading as _threading
_LIBS_LOCK = _threading.Lock()


def _load_libs():
    with _LIBS_LOCK:
        _load_libs_locked()


def _load_libs_locked():
    global _LIBS_LOADED, plt, pd, docx, Document, Inches, Pt, RGBColor, WD_ALIGN_PARAGRAPH, qn, OxmlElement, openpyxl, Workbook, Font, Color, Alignment, PatternFill, Border, Side, dataframe_to_rows, FPDF
    if _LIBS_LOADED:
        return
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        plt = None

    try:
        import pandas as pd
    except ImportError:
        pd = None

    try:
        import docx
        from docx import Document
        from docx.shared import Inches, Pt, RGBColor
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement
    except ImportError:
        docx = None
        Document = None

    try:
        import openpyxl
        from openpyxl import Workbook
        from openpyxl.styles import Font, Color, Alignment, PatternFill, Border, Side
        from openpyxl.utils.dataframe import dataframe_to_rows
    except ImportError:
        openpyxl = None
        Workbook = None

    try:
        from fpdf import FPDF
    except ImportError:
        FPDF = None
    _LIBS_LOADED = True


from skills.base_skill import BaseSkill, SkillResult
from utils.logger import get_logger

log = get_logger(__name__)

def parse_structure(raw):
    """content_structure from the model: a list/dict, or JSON text that is
    often slightly broken (Windows paths with single backslashes, a missing
    closing bracket, code fences). Returns (structure, error). Never falls
    back to printing the raw text into the document."""
    import re as _re
    if isinstance(raw, (list, dict)):
        return raw, ""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None, "content_structure is empty — send a JSON array of blocks."
    if not isinstance(raw, str):
        return [{"type": "paragraph", "text": str(raw)}], ""
    text = raw.strip()
    text = _re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    if not text.startswith(("[", "{")):
        # plain prose: that is a real paragraph, not broken JSON
        return [{"type": "paragraph", "text": t} for t in text.split("\n\n") if t.strip()], ""
    # Windows paths first ("C:\Users\me\b.png" holds \U, \m, \b …): turn their
    # backslashes into forward slashes so none is read as an escape.
    paths_fixed = _re.sub(r'[A-Za-z]:\\[^"]*', lambda m: _re.sub(r"\\+", "/", m.group(0)), text)
    attempts = [text,
                paths_fixed,
                _re.sub(r'\\(?![\\"/bfnrtu])', r"\\\\", paths_fixed),          # other lone backslashes
                text.replace("\\", "/")]                                          # paths → forward slashes
    for t in list(attempts):
        if not t.rstrip().endswith(("]", "}")):
            attempts.append(t + ("]" if t.startswith("[") else "}"))
    last = None
    for t in attempts:
        try:
            return json.loads(t, strict=False), ""
        except Exception as e:
            last = e
    return None, (f"content_structure isn't valid JSON ({last}). Nothing was written. Send it again as a JSON "
                  "array of blocks, using forward slashes in file paths.")


class DocumentSkill(BaseSkill):
    def __init__(self):
        self.output_dir = os.path.join(os.getcwd(), "Documents")
        os.makedirs(self.output_dir, exist_ok=True)
        self.temp_dir = os.path.join(os.getcwd(), "scratch", "temp_charts")
        os.makedirs(self.temp_dir, exist_ok=True)
        # Chromium start + web fonts + a page-1 preview: well past the 30s default.
        self.timeout = 240.0

    @property
    def name(self) -> str:
        return "generate_document"

    @property
    def description(self) -> str:
        return (
            "Create documents: PDF (designed, print-ready, any language), DOCX, XLSX or CSV. "
            "PDFs are rendered by a real browser engine, so text in every script (Sinhala, Tamil, Hindi, "
            "Arabic, Chinese …) comes out correctly in good fonts — always put text in the document as text, "
            "never paint it into a generated image. ONE call makes ONE file; for a multi-page PDF send every "
            "page in the same call."
        )

    def get_tool_definition(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description + (
                    " content_structure is a JSON array of blocks. Block types: "
                    "heading {text, level 1-4, size (pt), font, color, align, weight, shadow, uppercase, letter_spacing}; "
                    "paragraph {text, size, font, color, align, italic}; list {items, ordered}; "
                    "image {path, width ('70%'/'120mm'), height ('90mm'), fit 'cover'|'contain', radius, border, "
                    "border_color, shadow, caption}; spacer {height}; divider {color}; quote {text}; "
                    "table {headers, rows}; chart {chart_type bar|line|pie, data {labels, values}, title}; page_break. "
                    "For covers, posters or any designed sheet use page blocks — one per sheet: "
                    "{type:'page', background_image (path), background (CSS colour or gradient), overlay "
                    "(e.g. 'linear-gradient(rgba(40,20,0,.25), rgba(20,10,0,.7))'), frame true, frame_color, "
                    "align 'top'|'center'|'bottom'|'spread', padding, color, blocks:[...]} — e.g. 6 covers = one "
                    "PDF with 6 page blocks. Fonts: Abhaya Libre / Noto Serif Sinhala / Yaldevi (Sinhala), "
                    "Noto Serif Tamil, Cinzel, Cinzel Decorative, Playfair Display, Cormorant Garamond, EB Garamond, "
                    "Inter, Montserrat, Poppins, Oswald, Great Vibes; text in Sinhala/Tamil picks a matching font "
                    "automatically. Use forward slashes in paths inside the JSON. The result reports the page "
                    "count and a preview image of page 1 to check before you answer."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "action": {
                            "type": "string",
                            "enum": ["create", "append"],
                            "description": "create a new file, or append to an existing DOCX/XLSX/CSV."
                        },
                        "file_type": {
                            "type": "string",
                            "enum": ["pdf", "docx", "xlsx", "csv"],
                            "description": "The type of document."
                        },
                        "filename": {"type": "string", "description": "The name of the file."},
                        "title": {"type": "string",
                                  "description": "Document title (shown at the top of flowing documents; not on designed pages)."},
                        "content_structure": {
                            "type": "array",
                            "items": {"type": "object"},
                            "description": "The blocks (see above), in order."
                        },
                        "page_size": {"type": "string", "enum": ["A4", "A3", "A5", "Letter", "Legal"],
                                      "description": "PDF paper size (default A4)."},
                        "landscape": {"type": "boolean", "description": "PDF landscape orientation."},
                        "save_path": {"type": "string", "description": "Directory path."}
                    },
                    "required": ["file_type", "filename", "content_structure"]
                }
            }
        }

    async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
        _load_libs()
        action_raw = kwargs.get("action")
        action = (action_raw if action_raw is not None else "create").lower()

        file_type_raw = kwargs.get("file_type")
        file_type = (file_type_raw if file_type_raw is not None else "docx").lower()

        filename = kwargs.get("filename")
        if not filename:
            timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"document_{timestamp}.{file_type}"
        elif not filename.endswith(f".{file_type}"):
            filename = f"{filename}.{file_type}"

        title = kwargs.get("title", "Untitled Document")
        structure_raw = kwargs.get("content_structure") or kwargs.get("content") or kwargs.get("structure") or []
        save_path = kwargs.get("save_path")

        if save_path:
            save_path = save_path.replace("%USERPROFILE%", os.path.expanduser("~"))
            if save_path.startswith("~"):
                save_path = os.path.expanduser(save_path)
            os.makedirs(save_path, exist_ok=True)
            full_path = os.path.join(save_path, filename)
        else:
            full_path = os.path.join(self.output_dir, filename)

        structure, parse_error = parse_structure(structure_raw)
        if parse_error:
            return SkillResult(success=False, data="", error=parse_error)
        if isinstance(structure, dict):
            structure = structure.get("pages") or structure.get("blocks") or [structure]

        if progress_callback:
            progress_callback(f"{'Creating' if action == 'create' else 'Appending to'} {file_type.upper()}: {filename}...")

        try:
            if file_type == "docx":
                result_path = self._handle_docx(full_path, title, structure, action)
            elif file_type == "xlsx":
                result_path = self._handle_xlsx(full_path, title, structure, action)
            elif file_type == "pdf":
                return await self._render_pdf(full_path, title, structure, kwargs)
            elif file_type == "csv":
                result_path = self._handle_csv(full_path, structure, action)
            else:
                return SkillResult(success=False, data="", error=f"Unsupported file type: {file_type}")

            return SkillResult(
                success=True, 
                data=f"Document successfully {'created' if action == 'create' else 'updated'} at: {result_path}",
                metadata={"file_path": result_path}
            )
        except Exception as e:
            log.error(f"Error in document skill: {e}")
            return SkillResult(success=False, data="", error=str(e))

    def _handle_docx(self, path, title, structure, action):
        if Document is None:
            raise RuntimeError("The 'python-docx' library is not installed in the environment.")
        if action == "append" and os.path.exists(path):
            doc = Document(path)
        else:
            doc = Document()
            heading = doc.add_heading(title, 0)
            heading.alignment = WD_ALIGN_PARAGRAPH.CENTER

        for item in structure:
            i_type = item.get("type")
            if i_type == "heading":
                level = item.get("level", 1)
                doc.add_heading(item.get("text", ""), level)
            elif i_type == "paragraph":
                p = doc.add_paragraph(item.get("text", ""))
                if item.get("bold"):
                    p.runs[0].bold = True
            elif i_type == "table":
                headers = item.get("headers", [])
                rows = item.get("rows", [])
                table = doc.add_table(rows=1, cols=len(headers))
                table.style = 'Table Grid'
                
                # Header row styling
                hdr_cells = table.rows[0].cells
                for i, h in enumerate(headers):
                    hdr_cells[i].text = str(h)
                    # Add some "stunning" color to headers
                    shading_elm = OxmlElement('w:shd')
                    shading_elm.set(qn('w:fill'), '00D1FF') # Cyan
                    hdr_cells[i]._tc.get_or_add_tcPr().append(shading_elm)
                    hdr_cells[i].paragraphs[0].runs[0].font.color.rgb = RGBColor(255, 255, 255)
                    hdr_cells[i].paragraphs[0].runs[0].bold = True

                for row_data in rows:
                    row_cells = table.add_row().cells
                    for i, val in enumerate(row_data):
                        row_cells[i].text = str(val)
            elif i_type == "chart":
                chart_path = self._create_chart_image(item)
                if chart_path:
                    doc.add_picture(chart_path, width=Inches(5))
                    os.remove(chart_path) # Cleanup
            elif i_type == "page_break":
                doc.add_page_break()
            elif i_type == "image" or (i_type is None and item.get("path")):
                from skills.pdf_render import resolve_image
                src = resolve_image(item.get("path") or item.get("src") or "")
                if src:
                    doc.add_picture(src, width=Inches(6))
                    doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            elif i_type == "page":
                for sub in item.get("blocks") or []:
                    self._handle_docx_block(doc, sub)
                doc.add_page_break()

        doc.save(path)
        return path

    def _handle_xlsx(self, path, title, structure, action):
        if Workbook is None:
            raise RuntimeError("The 'openpyxl' library is not installed in the environment.")
        from openpyxl import load_workbook
        if action == "append" and os.path.exists(path):
            wb = load_workbook(path)
            ws = wb.active
            current_row = ws.max_row + 2
        else:
            wb = Workbook()
            ws = wb.active
            ws.title = "Summary"
            
            # Stunning Header
            ws['A1'] = title
            ws['A1'].font = Font(size=16, bold=True, color="00D1FF")
            ws.merge_cells('A1:E1')
            ws['A1'].alignment = Alignment(horizontal='center')
            current_row = 3
        for item in structure:
            i_type = item.get("type")
            if i_type == "heading":
                ws.cell(row=current_row, column=1, value=item.get("text")).font = Font(bold=True, size=12)
                current_row += 2
            elif i_type == "paragraph":
                ws.cell(row=current_row, column=1, value=item.get("text"))
                current_row += 1
            elif i_type == "table":
                headers = item.get("headers", [])
                rows = item.get("rows", [])
                
                # Headers
                for c, h in enumerate(headers, 1):
                    cell = ws.cell(row=current_row, column=c, value=h)
                    cell.font = Font(bold=True, color="FFFFFF")
                    cell.fill = PatternFill(start_color="00D1FF", end_color="00D1FF", fill_type="solid")
                    cell.alignment = Alignment(horizontal='center')
                
                current_row += 1
                for r_data in rows:
                    for c, val in enumerate(r_data, 1):
                        ws.cell(row=current_row, column=c, value=val)
                    current_row += 1
                current_row += 1
            elif i_type == "chart":
                # For XLSX, we can actually use openpyxl's chart objects, but for speed 
                # and consistency with Docx/PDF, let's embed the image version too.
                chart_path = self._create_chart_image(item)
                if chart_path:
                    from openpyxl.drawing.image import Image
                    img = Image(chart_path)
                    ws.add_image(img, f'A{current_row}')
                    current_row += 20 # Skip space for image
                    # os.remove(chart_path) # Don't remove yet, openpyxl needs it during save

        wb.save(path)
        return path

    def _handle_docx_block(self, doc, item):
        """One block inside a DOCX 'page' (designed pages degrade to plain content in Word)."""
        if not isinstance(item, dict):
            return
        t = item.get("type")
        if t == "heading":
            doc.add_heading(item.get("text", ""), min(int(item.get("level", 1) or 1), 4))
        elif t == "paragraph":
            doc.add_paragraph(item.get("text", ""))
        elif t == "image":
            from skills.pdf_render import resolve_image
            src = resolve_image(item.get("path") or "")
            if src:
                doc.add_picture(src, width=Inches(6))

    async def _render_pdf(self, path, title, structure, kwargs) -> SkillResult:
        from skills import pdf_render
        page_size = str(kwargs.get("page_size") or "A4")
        landscape = bool(kwargs.get("landscape"))
        html_doc, b = pdf_render.build_html(title if kwargs.get("title") else "", structure,
                                            page_size=page_size, landscape=landscape)
        pages_mode = any(isinstance(x, dict) and str(x.get("type", "")).lower() == "page" for x in structure)
        try:
            count = await pdf_render.render_pdf(html_doc, path, page_size=page_size, landscape=landscape,
                                                page_numbers=not pages_mode)
        except pdf_render.RenderError as e:
            return SkillResult(success=False, data="", error=str(e))
        except Exception as e:
            log.error(f"PDF render failed: {e}")
            return SkillResult(success=False, data="", error=f"PDF rendering failed: {e}")

        preview = None
        if pages_mode:
            prev_dir = os.path.join(self.temp_dir, "previews")
            os.makedirs(prev_dir, exist_ok=True)
            preview = await pdf_render.preview_png(
                html_doc, os.path.join(prev_dir, os.path.splitext(os.path.basename(path))[0] + "_page1.png"))
        lines = [f"PDF created at: {path}", f"Pages: {count}", f"Images placed: {b.images}"]
        if b.warnings:
            lines.append("Warnings: " + " | ".join(dict.fromkeys(b.warnings)))
        if preview:
            lines.append(f"Preview of page 1 (for checking only — not a deliverable): {preview}")
        lines.append("If this is the finished work, name this PDF in your final answer.")
        return SkillResult(success=True, data="\n".join(lines),
                           metadata={"file_path": path, "pages": count, "preview": preview or ""})

    def _handle_pdf(self, path, title, structure, action):
        if FPDF is None:
            raise RuntimeError("The 'fpdf2' library is not installed in the environment.")
        
        class CantoPDF(FPDF):
            def header(self):
                self.set_font('Arial', 'B', 15)
                self.set_text_color(0, 209, 255) # Cyan
                self.cell(0, 10, title, 0, 1, 'C')
                self.ln(5)

            def footer(self):
                self.set_y(-15)
                self.set_font('Arial', 'I', 8)
                self.cell(0, 10, f'Page {self.page_no()}', 0, 0, 'C')

        pdf = CantoPDF()
        pdf.add_page()
        pdf.set_font("Arial", size=12)

        for item in structure:
            i_type = item.get("type")
            if i_type == "heading":
                level = item.get("level", 1)
                size = 16 if level == 1 else 14
                pdf.set_font("Arial", 'B', size)
                pdf.cell(0, 10, item.get("text", ""), ln=True)
                pdf.ln(2)
            elif i_type == "paragraph":
                pdf.set_font("Arial", size=12)
                pdf.multi_cell(0, 10, item.get("text", ""))
                pdf.ln(2)
            elif i_type == "table":
                headers = item.get("headers", [])
                rows = item.get("rows", [])
                
                # Column width
                col_width = pdf.epw / len(headers)
                
                # Header
                pdf.set_font("Arial", 'B', 12)
                pdf.set_fill_color(0, 209, 255)
                pdf.set_text_color(255, 255, 255)
                for h in headers:
                    pdf.cell(col_width, 10, str(h), border=1, fill=True)
                pdf.ln()
                
                # Rows
                pdf.set_font("Arial", size=10)
                pdf.set_text_color(0, 0, 0)
                for r in rows:
                    for val in r:
                        pdf.cell(col_width, 10, str(val), border=1)
                    pdf.ln()
                pdf.ln(5)
            elif i_type == "chart":
                chart_path = self._create_chart_image(item)
                if chart_path:
                    pdf.image(chart_path, x=10, w=180)
                    pdf.ln(5)
                    os.remove(chart_path)
            elif i_type == "page_break":
                pdf.add_page()

        pdf.output(path)
        return path

    def _handle_csv(self, path, structure, action):
        # Find first table in structure and save as CSV
        for item in structure:
            if item.get("type") == "table":
                df = pd.DataFrame(item.get("rows"), columns=item.get("headers"))
                if action == "append" and os.path.exists(path):
                    df.to_csv(path, mode='a', header=False, index=False)
                else:
                    df.to_csv(path, index=False)
                return path
        raise ValueError("No table data found for CSV generation")

    def _create_chart_image(self, item):
        chart_type = item.get("chart_type", "bar")
        data = item.get("data", {})
        title = item.get("title", "Analytics")
        
        plt.figure(figsize=(8, 5))
        plt.style.use('dark_background') # Premium feel
        
        colors = ['#00D1FF', '#10B981', '#F59E0B', '#EF4444', '#8B5CF6']
        
        if chart_type == "bar":
            plt.bar(list(data.keys()), list(data.values()), color=colors[:len(data)])
        elif chart_type == "pie":
            plt.pie(list(data.values()), labels=list(data.keys()), autopct='%1.1f%%', colors=colors[:len(data)])
        elif chart_type == "line":
            plt.plot(list(data.keys()), list(data.values()), marker='o', color='#00D1FF', linewidth=2)
            
        plt.title(title, color='#00D1FF', pad=20)
        
        filename = f"chart_{uuid.uuid4().hex[:8]}.png"
        path = os.path.join(self.temp_dir, filename)
        plt.savefig(path, bbox_inches='tight', transparent=True)
        plt.close()
        return path
