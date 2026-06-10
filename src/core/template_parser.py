"""
Template Parser Engine.
Handles .docx template analysis, placeholder detection, content filling, and PDF/DOCX output.
"""

import re
import json
import shutil
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Optional, Any
import logging

from docx import Document
from docx.shared import Pt, Inches, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak

try:
    from docx2pdf import convert as docx2pdf_convert
    DOCX2PDF_AVAILABLE = True
except ImportError:
    DOCX2PDF_AVAILABLE = False

from src.config import AppSettings, APP_DATA_DIR

logger = logging.getLogger(__name__)


class OutputFormat(str, Enum):
    """Supported output formats."""
    DOCX = "docx"
    PDF = "pdf"


@dataclass
class PlaceholderInfo:
    """Information about a detected placeholder."""
    name: str                          # e.g., "Client_Name"
    raw_text: str                      # e.g., "{{Client_Name}}"
    location: str                      # e.g., "paragraph", "table", "header"
    paragraph_index: Optional[int] = None
    table_index: Optional[int] = None
    row_index: Optional[int] = None
    cell_index: Optional[int] = None
    description: str = ""              # AI-generated description of what this field should contain


@dataclass
class TemplateMetadata:
    """Metadata about an analyzed template."""
    name: str
    file_path: str
    template_type: str                 # e.g., "contract", "invoice", "proposal"
    placeholders: list[PlaceholderInfo] = field(default_factory=list)
    analyzed_at: str = field(default_factory=lambda: datetime.now().isoformat())
    description: str = ""
    sample_structure: dict = field(default_factory=dict)


class TemplateAnalyzer:
    """
    Analyzes document templates to extract structure and placeholders.
    """
    
    # Common placeholder patterns
    PLACEHOLDER_PATTERNS = [
        r"\{\{([^}]+)\}\}",           # {{placeholder}}
        r"\[\[([^\]]+)\]\]",           # [[placeholder]]
        r"<<([^>]+)>>",                # <<placeholder>>
        r"\$\{([^}]+)\}",              # ${placeholder}
        r"__([A-Z][A-Z_]+)__",         # __PLACEHOLDER__
    ]
    
    # Common template types and their expected placeholders
    TEMPLATE_SIGNATURES = {
        "contract": ["client", "date", "terms", "signature", "scope", "payment", "party"],
        "invoice": ["invoice", "amount", "total", "due", "item", "quantity", "price", "tax"],
        "proposal": ["project", "scope", "timeline", "budget", "deliverable", "objective"],
        "letter": ["recipient", "subject", "body", "sender", "date", "regards"],
        "agreement": ["party", "terms", "effective", "termination", "clause", "agree"],
    }
    
    def __init__(self):
        self.compiled_patterns = [re.compile(p, re.IGNORECASE) for p in self.PLACEHOLDER_PATTERNS]
    
    def analyze_template(self, file_path: str | Path) -> TemplateMetadata:
        """
        Analyze a .docx template to extract its structure and placeholders.
        
        Args:
            file_path: Path to the .docx template file.
        
        Returns:
            TemplateMetadata with all extracted information.
        """
        file_path = Path(file_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Template not found: {file_path}")
        
        if file_path.suffix.lower() != ".docx":
            raise ValueError(f"Unsupported file format: {file_path.suffix}. Only .docx is supported.")
        
        doc = Document(file_path)
        placeholders: list[PlaceholderInfo] = []
        full_text_parts: list[str] = []
        
        # Analyze paragraphs
        for para_idx, paragraph in enumerate(doc.paragraphs):
            text = paragraph.text
            full_text_parts.append(text)
            
            for pattern in self.compiled_patterns:
                for match in pattern.finditer(text):
                    placeholder_name = match.group(1).strip()
                    placeholders.append(PlaceholderInfo(
                        name=placeholder_name,
                        raw_text=match.group(0),
                        location="paragraph",
                        paragraph_index=para_idx,
                    ))
        
        # Analyze tables
        for table_idx, table in enumerate(doc.tables):
            for row_idx, row in enumerate(table.rows):
                for cell_idx, cell in enumerate(row.cells):
                    cell_text = cell.text
                    full_text_parts.append(cell_text)
                    
                    for pattern in self.compiled_patterns:
                        for match in pattern.finditer(cell_text):
                            placeholder_name = match.group(1).strip()
                            placeholders.append(PlaceholderInfo(
                                name=placeholder_name,
                                raw_text=match.group(0),
                                location="table",
                                table_index=table_idx,
                                row_index=row_idx,
                                cell_index=cell_idx,
                            ))
        
        # Analyze headers and footers
        for section in doc.sections:
            for header_para in section.header.paragraphs:
                for pattern in self.compiled_patterns:
                    for match in pattern.finditer(header_para.text):
                        placeholders.append(PlaceholderInfo(
                            name=match.group(1).strip(),
                            raw_text=match.group(0),
                            location="header",
                        ))
            
            for footer_para in section.footer.paragraphs:
                for pattern in self.compiled_patterns:
                    for match in pattern.finditer(footer_para.text):
                        placeholders.append(PlaceholderInfo(
                            name=match.group(1).strip(),
                            raw_text=match.group(0),
                            location="footer",
                        ))
        
        # Deduplicate placeholders by name
        seen_names = set()
        unique_placeholders = []
        for ph in placeholders:
            if ph.name not in seen_names:
                seen_names.add(ph.name)
                unique_placeholders.append(ph)
        
        # Detect template type
        full_text = " ".join(full_text_parts).lower()
        placeholder_names_lower = [ph.name.lower() for ph in unique_placeholders]
        template_type = self._detect_template_type(full_text, placeholder_names_lower)
        
        # Extract sample structure
        sample_structure = self._extract_structure(doc)
        
        return TemplateMetadata(
            name=file_path.stem,
            file_path=str(file_path),
            template_type=template_type,
            placeholders=unique_placeholders,
            description=f"Template with {len(unique_placeholders)} placeholders",
            sample_structure=sample_structure,
        )
    
    def _detect_template_type(self, full_text: str, placeholder_names: list[str]) -> str:
        """Detect the type of template based on content and placeholders."""
        scores = {}
        combined_text = full_text + " " + " ".join(placeholder_names)
        
        for template_type, keywords in self.TEMPLATE_SIGNATURES.items():
            score = sum(1 for keyword in keywords if keyword in combined_text)
            scores[template_type] = score
        
        if scores:
            best_type = max(scores, key=scores.get)
            if scores[best_type] > 0:
                return best_type
        
        return "general"
    
    def _extract_structure(self, doc: Document) -> dict:
        """Extract structural information from the document."""
        return {
            "paragraph_count": len(doc.paragraphs),
            "table_count": len(doc.tables),
            "section_count": len(doc.sections),
            "has_headers": any(s.header.paragraphs for s in doc.sections),
            "has_footers": any(s.footer.paragraphs for s in doc.sections),
        }


class TemplateParser:
    """
    Main template parser that fills placeholders and generates output documents.
    """
    
    def __init__(self, settings: Optional[AppSettings] = None):
        self.settings = settings or AppSettings.load()
        self.analyzer = TemplateAnalyzer()
        self._templates_cache: dict[str, TemplateMetadata] = {}
    
    def load_template_metadata(self, template_path: str | Path) -> TemplateMetadata:
        """Load or analyze template metadata."""
        template_path = str(template_path)
        
        if template_path not in self._templates_cache:
            self._templates_cache[template_path] = self.analyzer.analyze_template(template_path)
        
        return self._templates_cache[template_path]
    
    def get_required_fields(self, template_path: str | Path) -> list[str]:
        """Get list of required placeholder field names for a template."""
        metadata = self.load_template_metadata(template_path)
        return [ph.name for ph in metadata.placeholders]
    
    def fill_template(
        self,
        template_path: str | Path,
        data: dict[str, Any],
        output_path: Optional[str | Path] = None,
        output_format: OutputFormat = OutputFormat.PDF,
    ) -> Path:
        """
        Fill a template with data and save to the specified format.
        
        Args:
            template_path: Path to the .docx template.
            data: Dictionary mapping placeholder names to values.
            output_path: Optional output path. If not provided, generates one.
            output_format: Output format (PDF or DOCX).
        
        Returns:
            Path to the generated document.
        """
        template_path = Path(template_path)
        metadata = self.load_template_metadata(template_path)
        
        # Generate output path if not provided
        if output_path is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_dir = Path(self.settings.documents.output_dir)
            output_dir.mkdir(parents=True, exist_ok=True)
            output_path = output_dir / f"{metadata.name}_{timestamp}.{output_format.value}"
        else:
            output_path = Path(output_path)
        
        # Create a copy of the template to work with
        temp_docx = output_path.with_suffix(".docx")
        shutil.copy(template_path, temp_docx)
        
        # Fill the document
        self._fill_document(temp_docx, metadata, data)
        
        # Convert to PDF if needed
        if output_format == OutputFormat.PDF:
            pdf_path = output_path.with_suffix(".pdf")
            self._convert_to_pdf(temp_docx, pdf_path)
            
            # Clean up temp docx if we created one
            if str(output_path).endswith(".pdf"):
                temp_docx.unlink()
            
            return pdf_path
        
        return temp_docx
    
    def _fill_document(self, doc_path: Path, metadata: TemplateMetadata, data: dict[str, Any]) -> None:
        """Fill all placeholders in the document."""
        doc = Document(doc_path)
        
        # Build replacement map (placeholder raw text -> value)
        replacement_map = {}
        for ph in metadata.placeholders:
            value = data.get(ph.name, data.get(ph.name.lower(), ""))
            if value:
                replacement_map[ph.raw_text] = str(value)
        
        # Replace in paragraphs
        for paragraph in doc.paragraphs:
            self._replace_in_paragraph(paragraph, replacement_map)
        
        # Replace in tables
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        self._replace_in_paragraph(paragraph, replacement_map)
        
        # Replace in headers and footers
        for section in doc.sections:
            for paragraph in section.header.paragraphs:
                self._replace_in_paragraph(paragraph, replacement_map)
            for paragraph in section.footer.paragraphs:
                self._replace_in_paragraph(paragraph, replacement_map)
        
        doc.save(doc_path)
    
    def _replace_in_paragraph(self, paragraph, replacement_map: dict[str, str]) -> None:
        """
        Replace placeholders in a paragraph while preserving formatting.
        This handles the case where placeholder text might be split across runs.
        """
        # First, try simple replacement within runs
        for run in paragraph.runs:
            for placeholder, value in replacement_map.items():
                if placeholder in run.text:
                    run.text = run.text.replace(placeholder, value)
        
        # Then, handle split placeholders by checking full paragraph text
        full_text = paragraph.text
        for placeholder, value in replacement_map.items():
            if placeholder in full_text:
                # Rebuild the paragraph text
                new_text = full_text.replace(placeholder, value)
                if new_text != full_text:
                    # Clear and rebuild - preserving first run's formatting
                    if paragraph.runs:
                        first_run = paragraph.runs[0]
                        # Save formatting
                        font_name = first_run.font.name
                        font_size = first_run.font.size
                        font_bold = first_run.font.bold
                        font_italic = first_run.font.italic
                        
                        # Clear all runs
                        for run in paragraph.runs:
                            run.text = ""
                        
                        # Set new text with preserved formatting
                        first_run.text = new_text
                        first_run.font.name = font_name
                        first_run.font.size = font_size
                        first_run.font.bold = font_bold
                        first_run.font.italic = font_italic
    
    def _convert_to_pdf(self, docx_path: Path, pdf_path: Path) -> None:
        """Convert DOCX to PDF."""
        if DOCX2PDF_AVAILABLE:
            try:
                docx2pdf_convert(str(docx_path), str(pdf_path))
                return
            except Exception as e:
                logger.warning(f"docx2pdf conversion failed: {e}. Falling back to ReportLab.")
        
        # Fallback: Use ReportLab to generate PDF from scratch
        self._generate_pdf_with_reportlab(docx_path, pdf_path)
    
    def _generate_pdf_with_reportlab(self, docx_path: Path, pdf_path: Path) -> None:
        """Generate PDF using ReportLab (fallback when docx2pdf unavailable)."""
        doc = Document(docx_path)
        
        # Create PDF
        pdf = SimpleDocTemplate(
            str(pdf_path),
            pagesize=letter,
            rightMargin=72,
            leftMargin=72,
            topMargin=72,
            bottomMargin=72,
        )
        
        styles = getSampleStyleSheet()
        
        # Custom styles
        styles.add(ParagraphStyle(
            name="CustomBody",
            parent=styles["Normal"],
            fontSize=11,
            leading=14,
            spaceBefore=6,
            spaceAfter=6,
        ))
        
        styles.add(ParagraphStyle(
            name="CustomHeading",
            parent=styles["Heading1"],
            fontSize=14,
            leading=18,
            spaceBefore=12,
            spaceAfter=6,
            textColor=colors.HexColor("#333333"),
        ))
        
        story = []
        
        # Convert paragraphs
        for paragraph in doc.paragraphs:
            text = paragraph.text.strip()
            if not text:
                story.append(Spacer(1, 12))
                continue
            
            # Detect headings by style or formatting
            style_name = paragraph.style.name if paragraph.style else ""
            if "heading" in style_name.lower() or (paragraph.runs and paragraph.runs[0].bold):
                story.append(Paragraph(text, styles["CustomHeading"]))
            else:
                story.append(Paragraph(text, styles["CustomBody"]))
        
        # Convert tables
        for table in doc.tables:
            table_data = []
            for row in table.rows:
                row_data = [cell.text for cell in row.cells]
                table_data.append(row_data)
            
            if table_data:
                t = Table(table_data)
                t.setStyle(TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#f0f0f0")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.black),
                    ("ALIGN", (0, 0), (-1, -1), "LEFT"),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 10),
                    ("BOTTOMPADDING", (0, 0), (-1, 0), 12),
                    ("GRID", (0, 0), (-1, -1), 1, colors.HexColor("#cccccc")),
                ]))
                story.append(Spacer(1, 12))
                story.append(t)
                story.append(Spacer(1, 12))
        
        pdf.build(story)


class TemplateManager:
    """
    Manages template storage, retrieval, and metadata caching.
    """
    
    def __init__(self, settings: Optional[AppSettings] = None):
        self.settings = settings or AppSettings.load()
        self.templates_dir = Path(self.settings.documents.templates_dir)
        self.templates_dir.mkdir(parents=True, exist_ok=True)
        self.metadata_file = self.templates_dir / "templates_metadata.json"
        self._metadata: dict[str, dict] = self._load_metadata()
        self.analyzer = TemplateAnalyzer()
    
    def _load_metadata(self) -> dict[str, dict]:
        """Load cached template metadata from disk."""
        if self.metadata_file.exists():
            with open(self.metadata_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}
    
    def _save_metadata(self) -> None:
        """Save template metadata to disk."""
        with open(self.metadata_file, "w", encoding="utf-8") as f:
            json.dump(self._metadata, f, indent=2, default=str)
    
    def import_template(self, source_path: str | Path, analyze: bool = True) -> TemplateMetadata:
        """
        Import a template file into the templates directory.
        
        Args:
            source_path: Path to the source template file.
            analyze: Whether to analyze the template structure.
        
        Returns:
            TemplateMetadata for the imported template.
        """
        source_path = Path(source_path)
        if not source_path.exists():
            raise FileNotFoundError(f"Template not found: {source_path}")
        
        # Copy to templates directory
        dest_path = self.templates_dir / source_path.name
        
        # Handle duplicate names
        counter = 1
        while dest_path.exists():
            dest_path = self.templates_dir / f"{source_path.stem}_{counter}{source_path.suffix}"
            counter += 1
        
        shutil.copy(source_path, dest_path)
        
        # Analyze template
        if analyze:
            metadata = self.analyzer.analyze_template(dest_path)
            self._metadata[str(dest_path)] = {
                "name": metadata.name,
                "file_path": str(dest_path),
                "template_type": metadata.template_type,
                "placeholders": [
                    {"name": ph.name, "raw_text": ph.raw_text, "location": ph.location}
                    for ph in metadata.placeholders
                ],
                "analyzed_at": metadata.analyzed_at,
                "description": metadata.description,
            }
            self._save_metadata()
            return metadata
        
        return TemplateMetadata(
            name=dest_path.stem,
            file_path=str(dest_path),
            template_type="unknown",
        )
    
    def list_templates(self) -> list[dict]:
        """List all imported templates with their metadata."""
        templates = []
        for path, meta in self._metadata.items():
            if Path(path).exists():
                templates.append(meta)
        return templates
    
    def get_template(self, name: str) -> Optional[TemplateMetadata]:
        """Get template metadata by name."""
        for path, meta in self._metadata.items():
            if meta.get("name") == name and Path(path).exists():
                return TemplateMetadata(
                    name=meta["name"],
                    file_path=meta["file_path"],
                    template_type=meta["template_type"],
                    placeholders=[
                        PlaceholderInfo(
                            name=ph["name"],
                            raw_text=ph["raw_text"],
                            location=ph["location"],
                        )
                        for ph in meta.get("placeholders", [])
                    ],
                    analyzed_at=meta.get("analyzed_at", ""),
                    description=meta.get("description", ""),
                )
        return None
    
    def delete_template(self, name: str) -> bool:
        """Delete a template by name."""
        for path, meta in list(self._metadata.items()):
            if meta.get("name") == name:
                Path(path).unlink(missing_ok=True)
                del self._metadata[path]
                self._save_metadata()
                return True
        return False
